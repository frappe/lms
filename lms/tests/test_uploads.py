import base64
import io
import os
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.client import set_value
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.course_transfer.upload import upload_zip
from lms.lms.roles import Role
from lms.lms.uploads import remove_unfinished_uploads, upload_file, uploads_through_frappe
from lms.tests.test_helpers import BaseTestUtils

PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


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

	def test_the_daily_job_removes_only_uploads_left_unfinished_for_a_day(self):
		files = Path(frappe.get_site_path("private", "files"))
		before = set(files.glob(".upload-*"))
		for filename in ("left.mp4", "running.mp4"):
			chunk = {"chunk_index": 0, "total_chunk_count": 2, "chunk_byte_offset": 0, "total_file_size": 4}
			self.upload_as(self.student, b"ab", filename, **chunk)
		left, running = sorted(set(files.glob(".upload-*")) - before, key=lambda path: path.stat().st_mtime)
		self.addCleanup(running.unlink, missing_ok=True)
		two_days_ago = time.time() - 2 * 24 * 60 * 60
		os.utime(left, (two_days_ago, two_days_ago))
		remove_unfinished_uploads()
		self.assertEqual((left.exists(), running.exists()), (False, True))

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

	def test_a_learner_upload_is_private_whatever_the_request_asks(self):
		for filename, content in (("notes.txt", b"plain notes"), ("photo.png", PNG)):
			with self.subTest(filename=filename):
				file = self.upload_as(self.student, content, filename, is_private=0)
				saved = frappe.get_doc("File", file.name)
				self.assertEqual(saved.is_private, 1)
				self.assertTrue(saved.file_url.startswith("/private/"))

	def test_a_learner_picture_is_public_once_it_is_their_profile_or_cover_image(self):
		for fieldname in ("user_image", "cover_image"):
			with self.subTest(fieldname=fieldname):
				file = self.upload_as(self.student, PNG, f"{fieldname}.png", is_private=0)
				frappe.set_user(self.student)
				set_value("User", self.student, fieldname, file.file_url)
				public_url = frappe.db.get_value("User", self.student, fieldname)
				self.assertTrue(public_url.startswith("/files/"))
				self.assertEqual(frappe.db.get_value("File", file.name, "is_private"), 0)

	def test_a_profile_image_that_is_not_a_picture_is_refused(self):
		# The name of a picture is not enough.
		file = self.upload_as(self.student, b"plain text", "fake.png", is_private=0)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.ValidationError):
			set_value("User", self.student, "user_image", file.file_url)
		self.assertEqual(frappe.db.get_value("File", file.name, "is_private"), 1)

	def test_a_picture_with_the_extension_of_another_picture_is_published(self):
		file = self.upload_as(self.student, PNG, "saved-as.jpg", is_private=0)
		frappe.set_user(self.student)
		set_value("User", self.student, "user_image", file.file_url)
		self.assertEqual(frappe.db.get_value("File", file.name, "is_private"), 0)

	def test_a_renamed_file_is_not_published(self):
		"""The file is served under its URL, so a new `file_name` makes no picture of it."""
		file = self.upload_as(self.student, PNG + b"not a picture", "tool.txt", is_private=0)
		frappe.db.set_value("File", file.name, "file_name", "tool.png")
		frappe.set_user(self.student)
		with self.assertRaises(frappe.ValidationError):
			set_value("User", self.student, "user_image", file.file_url)
		self.assertEqual(frappe.db.get_value("File", file.name, "is_private"), 1)

	def test_a_learner_file_from_another_upload_method_is_private(self):
		"""Frappe's upload_file and other apps make the File themselves."""
		self.upload_as(self.student, b"sets the request", "request.txt", is_private=1)
		frappe.set_user(self.student)
		for named in ({"file_name": "other-way.txt"}, {"file_url": "/files/other-way.txt"}):
			with self.subTest(**named):
				# nosemgrep: lms-unjustified-ignore-permissions - stands in for another app's upload method
				file = frappe.get_doc(
					{"doctype": "File", "is_private": 0, "content": f"other way {named}".encode(), **named}
				).insert(ignore_permissions=True)
				saved = frappe.get_doc("File", file.name)
				self.assertEqual(saved.is_private, 1)
				self.assertTrue(saved.file_url.startswith("/private/"))
				self.assertEqual(saved.get_content(), f"other way {named}")

	def test_a_row_that_names_a_public_file_leaves_it_public(self):
		instructor = self._user("Upload Instructor", Role.INSTRUCTOR)
		banner = self.upload_as(instructor, b"a public banner", "banner.txt", is_private=0)
		# The same bytes again: Frappe points the new row at the stored file.
		self.upload_as(self.student, b"sets the request", "request.txt", is_private=1)
		frappe.set_user(self.student)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for another app's upload method
		frappe.get_doc(
			{"doctype": "File", "file_name": "banner.txt", "is_private": 0, "content": b"a public banner"}
		).insert(ignore_permissions=True)
		saved = frappe.get_doc("File", banner.name)
		self.assertEqual(saved.is_private, 0)
		self.assertEqual(saved.get_content(), "a public banner")

	def test_staff_still_upload_public_files(self):
		instructor = self._user("Upload Instructor", Role.INSTRUCTOR)
		file = self.upload_as(instructor, b"a handout", "handout.txt", is_private=0)
		self.assertEqual(frappe.get_doc("File", file.name).is_private, 0)

	def test_a_learner_cannot_publish_a_private_file_later(self):
		file = self.upload_as(self.student, b"later notes", "later.txt", is_private=1)
		frappe.set_user(self.student)
		saved = frappe.get_doc("File", file.name)
		# A request sends the value as text.
		for value in (0, "0"):
			with self.subTest(value=value):
				saved = frappe.get_doc("File", file.name)
				saved.is_private = value
				saved.save(ignore_permissions=True)
				self.assertEqual(frappe.get_doc("File", file.name).is_private, 1)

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
