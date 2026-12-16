import io
import zipfile
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.api import upload_zip
from lms.lms.test_helpers import BaseTestUtils


def _zip_bytes() -> bytes:
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		archive.writestr("imsmanifest.xml", "<manifest />")
	return buffer.getvalue()


class UploadRequests:
	"""Calls `upload_method` the way a multipart request does, whole or in chunks."""

	upload_method = staticmethod(upload_zip)

	def setUp(self):
		super().setUp()
		self._previous_request = getattr(frappe.local, "request", None)

	def tearDown(self):
		frappe.local.request = self._previous_request
		frappe.set_user("Administrator")
		super().tearDown()

	def _upload_as(self, user, content, filename="course.zip", **form):
		frappe.local.request = Request(
			EnvironBuilder(method="POST", data={"file": (io.BytesIO(content), filename)}).get_environ()
		)
		frappe.set_user(user)
		frappe.local.form_dict = frappe._dict(form)
		return self.upload_method()

	def _upload_in_chunks(self, user, content, filename="course.zip", chunk_size=40, **form):
		chunks = [content[i : i + chunk_size] for i in range(0, len(content), chunk_size)]
		return [
			self._upload_as(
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


class TestUploadZip(UploadRequests, BaseTestUtils):
	"""upload_file refuses a ZIP from anyone without desk access, which is every LMS
	role, so course import and SCORM chapters upload through this instead (#2690)."""

	def setUp(self):
		super().setUp()
		self.creator = self._create_user("zip-creator@example.com", "Zip", "Creator", ["Course Creator"])
		self.moderator = self._create_user("zip-moderator@example.com", "Zip", "Moderator", ["Moderator"])
		self.student = self._create_user("zip-student@example.com", "Zip", "Student", ["LMS Student"])
		frappe.cache.delete_keys("rl:lms.lms.api.upload_zip")

	def test_the_roles_that_build_courses_can_upload_a_zip(self):
		for user in (self.creator.name, self.moderator.name):
			with self.subTest(user=user):
				file = self._upload_as(user, _zip_bytes())

				row = frappe.db.get_value(
					"File", file["name"], ["is_private", "owner", "file_url"], as_dict=True
				)
				self.assertEqual((row.is_private, row.owner), (1, user))
				self.assertTrue(row.file_url.startswith("/private/files/"))
				self.assertTrue(file["file_name"].endswith(".zip"))

	def test_other_users_cannot(self):
		with self.assertRaises(frappe.PermissionError):
			self._upload_as(self.student.name, _zip_bytes())

	def test_only_a_zip_archive_is_accepted(self):
		cases = {
			"named something else": (_zip_bytes(), "course.html"),
			"not an archive inside": (b"<script>alert(1)</script>", "course.zip"),
		}
		for case, (content, filename) in cases.items():
			with self.subTest(case=case), self.assertRaises(frappe.ValidationError):
				self._upload_as(self.creator.name, content, filename)

	def test_a_zip_uploaded_in_chunks_is_saved_whole(self):
		"""A large SCORM package is sent in chunks, each under the web server's body limit."""
		content = _zip_bytes()
		*partial, file = self._upload_in_chunks(self.creator.name, content)

		self.assertTrue(partial)
		self.assertEqual(partial, [None] * len(partial))
		self.assertEqual(frappe.get_doc("File", file["name"]).get_content(), content)

	def test_a_retried_chunk_replaces_itself(self):
		content = _zip_bytes()
		half = len(content) // 2
		chunk = dict(total_chunk_count=2, total_file_size=len(content))
		self._upload_as(self.creator.name, content[:half], chunk_index=0, chunk_byte_offset=0, **chunk)
		self._upload_as(self.creator.name, content[:half], chunk_index=0, chunk_byte_offset=0, **chunk)
		file = self._upload_as(
			self.creator.name, content[half:], chunk_index=1, chunk_byte_offset=half, **chunk
		)

		self.assertEqual(frappe.get_doc("File", file["name"]).get_content(), content)

	def test_a_chunk_past_a_missing_one_is_refused(self):
		content = _zip_bytes()
		with self.assertRaises(frappe.ValidationError):
			self._upload_as(
				self.creator.name,
				content,
				"never-started.zip",
				chunk_index=1,
				total_chunk_count=2,
				chunk_byte_offset=10,
			)

	def test_a_chunked_upload_over_the_size_limit_is_refused(self):
		with patch("lms.lms.uploads.get_max_file_size", return_value=10):
			with self.assertRaises(MaxFileSizeReachedError):
				self._upload_as(
					self.creator.name,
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
				self._upload_in_chunks(self.creator.name, content)
			with self.subTest(upload="in one request"), self.assertRaises(MaxFileSizeReachedError):
				self._upload_as(self.creator.name, content)

	def test_uploads_are_rate_limited_per_user(self):
		for _ in range(200):
			with self.assertRaises(frappe.ValidationError):
				self._upload_as(self.creator.name, b"", "not-a-zip.txt")
		with self.assertRaises(frappe.RateLimitExceededError):
			self._upload_as(self.creator.name, _zip_bytes())

		file = self._upload_as(self.moderator.name, _zip_bytes())
		self.assertTrue(file["name"])
