import io
import zipfile
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.course_transfer.upload import upload_zip
from lms.lms.roles import Role
from lms.lms.uploads import upload_file, uploads_through_frappe
from lms.tests.test_helpers import BaseTestUtils


def _zip_bytes() -> bytes:
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		archive.writestr("imsmanifest.xml", "<manifest />")
	return buffer.getvalue()


def rename_upload(doc):
	doc.file_name = f"scanned-{doc.file_name}"
	return doc


class UploadRequests(BaseTestUtils):
	"""Calls `upload_method` the way a multipart request does, whole or in chunks."""

	upload_method = staticmethod(upload_zip)

	def setUp(self):
		super().setUp()
		self._previous_request = getattr(frappe.local, "request", None)

	def tearDown(self):
		frappe.local.request = self._previous_request
		frappe.set_user("Administrator")
		super().tearDown()

	def upload_as(self, user, content, filename="course.zip", **form):
		frappe.local.request = Request(
			EnvironBuilder(method="POST", data={"file": (io.BytesIO(content), filename)}).get_environ()
		)
		frappe.local.request_ip = "127.0.0.1"
		frappe.set_user(user)
		frappe.local.form_dict = frappe._dict(form)
		return self.upload_method()

	def upload_in_chunks(self, user, content, filename="course.zip", chunk_size=40, **form):
		chunks = [content[i : i + chunk_size] for i in range(0, len(content), chunk_size)]
		return [
			self.upload_as(
				user,
				chunk,
				filename,
				chunk_index=index,
				total_chunk_count=len(chunks),
				chunk_byte_offset=index * chunk_size,
				total_file_size=len(content),
				**form,
			)
			for index, chunk in enumerate(chunks)
		]


class TestUploadFile(UploadRequests):
	"""Frappe's upload_file takes no chunks before 17 and refuses learners some media, so
	Learning's own one takes those."""

	upload_method = staticmethod(upload_file)

	def setUp(self):
		super().setUp()
		self.student = self._user("Upload Student")
		self.other = self._user("Upload Other")
		frappe.cache.delete_keys("rl:lms.lms.uploads.upload_file")

	def test_a_learner_uploads_a_video_in_chunks(self):
		content = bytes(range(256))
		*partial, file = self.upload_in_chunks(self.student, content, "answer.mp4", is_private=1)

		self.assertEqual(partial, [None] * len(partial))
		saved = frappe.get_doc("File", file.name)
		self.assertEqual((saved.owner, saved.is_private), (self.student, 1))
		self.assertEqual(saved.get_content(), content)

	def test_a_file_cannot_be_attached_to_a_record_the_caller_cannot_write(self):
		with self.assertRaises(frappe.PermissionError):
			self.upload_as(self.student, b"%PDF", "notes.pdf", doctype="User", docname=self.other)

	def test_guests_cannot_upload(self):
		with self.assertRaises(frappe.PermissionError):
			self.upload_as("Guest", b"%PDF", "notes.pdf")

	def test_only_staff_upload_through_frappe_from_version_17(self):
		instructor = self._user("Upload Instructor", Role.INSTRUCTOR)
		for version, user, expected in (
			("16.2.0", instructor, False),
			("17.0.0-dev", instructor, True),
			("17.0.0-dev", self.student, False),
		):
			frappe.set_user(user)
			with self.subTest(version=version, user=user), patch("frappe.__version__", version):
				self.assertEqual(uploads_through_frappe(), expected)

	def test_a_learner_uploads_audio_and_webp(self):
		"""Frappe's upload_file refuses a Website User both."""
		for filename in ("answer.mp3", "answer.wav", "photo.webp"):
			with self.subTest(filename=filename):
				self.assertTrue(self.upload_as(self.student, b"media", filename, is_private=1).name)

	def test_an_app_can_change_a_learners_file_before_it_is_saved(self):
		with self.patch_hooks({"after_file_upload": [f"{__name__}.rename_upload"]}):
			file = self.upload_as(self.student, b"notes", "notes.txt", is_private=1)

		self.assertEqual(frappe.db.get_value("File", file.name, "file_name"), "scanned-notes.txt")


class TestUploadZip(UploadRequests):
	"""Frappe's upload_file takes no chunks before 17, so course import and SCORM chapters
	upload through this instead."""

	def setUp(self):
		super().setUp()
		self.instructor = self._user("Zip Instructor", Role.INSTRUCTOR)
		self.moderator = self._user("Zip Moderator", Role.MODERATOR)
		self.student = self._user("Zip Student")
		frappe.cache.delete_keys("rl:lms.lms.course_transfer.upload.upload_zip")

	def test_the_roles_that_build_courses_can_upload_a_zip(self):
		for user in (self.instructor, self.moderator):
			with self.subTest(user=user):
				file = self.upload_as(user, _zip_bytes())
				row = frappe.db.get_value(
					"File", file["name"], ["is_private", "owner", "file_url"], as_dict=True
				)
				self.assertEqual((row.is_private, row.owner), (1, user))
				self.assertTrue(row.file_url.startswith("/private/files/"))

	def test_other_users_cannot(self):
		with self.assertRaises(frappe.PermissionError):
			self.upload_as(self.student, _zip_bytes())

	def test_only_a_zip_archive_is_accepted(self):
		cases = {
			"named something else": (_zip_bytes(), "course.html"),
			"not an archive inside": (b"<script>alert(1)</script>", "course.zip"),
		}
		for case, (content, filename) in cases.items():
			with self.subTest(case=case), self.assertRaises(frappe.ValidationError):
				self.upload_as(self.instructor, content, filename)

	def test_a_zip_uploaded_in_chunks_is_saved_whole(self):
		content = _zip_bytes()
		*partial, file = self.upload_in_chunks(self.instructor, content)

		self.assertTrue(partial)
		self.assertEqual(partial, [None] * len(partial))
		self.assertEqual(frappe.get_doc("File", file["name"]).get_content(), content)

	def test_a_retried_chunk_replaces_itself(self):
		content = _zip_bytes()
		half = len(content) // 2
		chunk = {"total_chunk_count": 2, "total_file_size": len(content)}
		self.upload_as(self.instructor, content[:half], chunk_index=0, chunk_byte_offset=0, **chunk)
		self.upload_as(self.instructor, content[:half], chunk_index=0, chunk_byte_offset=0, **chunk)
		file = self.upload_as(self.instructor, content[half:], chunk_index=1, chunk_byte_offset=half, **chunk)

		self.assertEqual(frappe.get_doc("File", file["name"]).get_content(), content)

	def test_a_chunk_past_a_missing_one_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.upload_as(
				self.instructor,
				_zip_bytes(),
				"never-started.zip",
				chunk_index=1,
				total_chunk_count=2,
				chunk_byte_offset=10,
			)

	def test_a_chunked_upload_over_the_size_limit_is_refused(self):
		with patch("lms.lms.uploads.get_max_file_size", return_value=10):
			with self.assertRaises(MaxFileSizeReachedError):
				self.upload_as(
					self.instructor,
					b"PK",
					chunk_index=0,
					total_chunk_count=5,
					chunk_byte_offset=0,
					total_file_size=50,
				)

	def test_an_archive_is_capped_below_a_larger_site_limit(self):
		"""The last chunk reads the whole archive into memory, so a 50 GB site limit must not apply."""
		content = _zip_bytes()
		with (
			patch("lms.lms.uploads.get_max_file_size", return_value=50 * 1024**3),
			patch("lms.lms.uploads.UPLOAD_MAX_SIZE", len(content) - 1),
		):
			with self.subTest(upload="in chunks"), self.assertRaises(MaxFileSizeReachedError):
				self.upload_in_chunks(self.instructor, content)
			with self.subTest(upload="in one request"), self.assertRaises(MaxFileSizeReachedError):
				self.upload_as(self.instructor, content)

	def test_uploads_are_rate_limited_per_user(self):
		for _ in range(200):
			with self.assertRaises(frappe.ValidationError):
				self.upload_as(self.instructor, b"", "not-a-zip.txt")
		with self.assertRaises(frappe.RateLimitExceededError):
			self.upload_as(self.instructor, _zip_bytes())

		self.assertTrue(self.upload_as(self.moderator, _zip_bytes())["name"])
