import base64
import os
from unittest.mock import patch

import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.uploads import frappe_takes_upload_chunks, upload_file
from lms.tests.api.test_upload_zip import UploadRequests

PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class TestChunkedUploadFile(UploadRequests, BaseTestUtils):
	"""Frappe's upload_file takes no chunks before 17, so Learning's own one does, for the
	learners and course creators who have no desk access yet."""

	upload_method = staticmethod(upload_file)

	def setUp(self):
		super().setUp()
		self.student = self._create_user("upload-student@example.com", "Upload", "Student", ["LMS Student"])
		self.other = self._create_user("upload-other@example.com", "Upload", "Other", ["LMS Student"])
		self.creator = self._create_user(
			"upload-creator@example.com", "Upload", "Creator", ["Course Creator"]
		)
		# Frappe gives a new row the stored file of the same content, so each test has its own.
		self.hash = frappe.generate_hash(length=8).lower()
		frappe.cache.delete_keys("rl:lms.lms.uploads.upload_file")

	def _picture(self) -> bytes:
		return PNG + self.hash.encode()

	def _upload(self, user, content, filename, **form):
		file = self._upload_as(user.name, content, filename, **form)
		self._remove_after_test(file)
		return file

	def _insert_public_file(self, user, content, filename):
		"""A File made the way Frappe's upload_file and other apps make it."""
		self._upload(user, f"sets the request {self.hash}".encode(), "request.txt", is_private=1)
		# nosemgrep: lms-unjustified-ignore-permissions - stands in for another app's upload method
		file = frappe.get_doc(
			{"doctype": "File", "file_name": filename, "is_private": 0, "content": content}
		).insert(ignore_permissions=True)
		self._remove_after_test(file)
		return file

	def _remove_after_test(self, file):
		self.addCleanup(self._remove_from_disk, file.name)

	@staticmethod
	def _remove_from_disk(name):
		file_url = frappe.db.get_value("File", name, "file_url")
		if not file_url:
			return
		path = frappe.get_site_path(
			*(["public"] if file_url.startswith("/files/") else []), file_url.lstrip("/")
		)
		if os.path.exists(path):
			os.remove(path)

	def _save_on_profile(self, fieldname, file_url):
		"""The learner saves their own profile, as the profile page does."""
		frappe.set_user(self.student.name)
		user = frappe.get_doc("User", self.student.name)
		user.set(fieldname, file_url)
		# nosemgrep: lms-unjustified-ignore-permissions - the test is about the image, not the right to save
		user.save(ignore_permissions=True)

	def _stored(self, file):
		return frappe.get_doc("File", file.name)

	def test_a_learner_without_desk_access_uploads_a_video_in_chunks(self):
		content = bytes(range(256))
		*partial, file = self._upload_in_chunks(self.student.name, content, "answer.mp4", is_private=1)

		self.assertEqual(partial, [None] * len(partial))
		saved = frappe.get_doc("File", file.name)
		self.assertEqual((saved.owner, saved.is_private), (self.student.name, 1))
		self.assertEqual(saved.get_content(), content)

	def test_a_learner_gets_upload_files_list_of_types(self):
		with self.assertRaises(frappe.ValidationError):
			self._upload_as(self.student.name, b"#!/bin/sh", "run.sh")

	def test_a_file_cannot_be_attached_to_a_record_the_caller_cannot_write(self):
		with self.assertRaises(frappe.PermissionError):
			self._upload_as(self.student.name, b"%PDF", "notes.pdf", doctype="User", docname=self.other.name)

	def test_guests_cannot_upload(self):
		with self.assertRaises(frappe.PermissionError):
			self._upload_as("Guest", b"%PDF", "notes.pdf")

	def test_frappe_takes_chunks_from_version_17(self):
		for version, expected in (("15.80.0", False), ("16.2.0", False), ("17.0.0-dev", True)):
			with self.subTest(version=version), patch("frappe.__version__", version):
				self.assertEqual(frappe_takes_upload_chunks(), expected)

	def test_a_learner_upload_is_private_whatever_the_request_asks(self):
		for filename, content in (("notes.txt", self.hash.encode()), ("photo.png", self._picture())):
			with self.subTest(filename=filename):
				saved = self._stored(self._upload(self.student, content, filename, is_private=0))
				self.assertEqual(saved.is_private, 1)
				self.assertTrue(saved.file_url.startswith("/private/"))

	def test_a_learner_picture_is_public_once_it_is_their_profile_or_cover_image(self):
		for fieldname in ("user_image", "cover_image"):
			with self.subTest(fieldname=fieldname):
				content = self._picture() + fieldname.encode()
				file = self._upload(self.student, content, f"{fieldname}.png", is_private=0)
				self._save_on_profile(fieldname, file.file_url)
				saved = self._stored(file)
				self.assertEqual(frappe.db.get_value("User", self.student.name, fieldname), saved.file_url)
				self.assertTrue(saved.file_url.startswith("/files/"))
				self.assertEqual(saved.is_private, 0)
				self.assertTrue(os.path.exists(saved.get_full_path()))

	def test_a_profile_image_that_is_not_a_picture_is_refused(self):
		# The name of a picture is not enough.
		file = self._upload(self.student, f"plain text {self.hash}".encode(), "fake.png", is_private=0)
		with self.assertRaises(frappe.ValidationError):
			self._save_on_profile("user_image", file.file_url)
		self.assertEqual(self._stored(file).is_private, 1)

	def test_a_picture_with_the_extension_of_another_picture_is_published(self):
		file = self._upload(self.student, self._picture(), "saved-as.jpg", is_private=0)
		self._save_on_profile("user_image", file.file_url)
		self.assertEqual(self._stored(file).is_private, 0)

	def test_a_renamed_file_is_not_published(self):
		"""The file is served under its URL, so a new `file_name` makes no picture of it."""
		file = self._upload(self.student, self._picture(), "tool.txt", is_private=0)
		frappe.db.set_value("File", file.name, "file_name", "tool.png")
		with self.assertRaises(frappe.ValidationError):
			self._save_on_profile("user_image", file.file_url)
		self.assertEqual(self._stored(file).is_private, 1)

	def test_a_learner_file_from_another_upload_method_is_private(self):
		content = f"other way {self.hash}"
		saved = self._stored(self._insert_public_file(self.student, content.encode(), "other-way.txt"))
		self.assertEqual(saved.is_private, 1)
		self.assertTrue(saved.file_url.startswith("/private/"))
		self.assertEqual(saved.get_content(), content)

	def test_a_row_that_names_a_public_file_leaves_it_public(self):
		content = f"a public banner {self.hash}"
		banner = self._upload(self.creator, content.encode(), "banner.txt", is_private=0)
		# The same bytes again: Frappe points the new row at the stored file.
		self._insert_public_file(self.student, content.encode(), "banner.txt")
		saved = self._stored(banner)
		self.assertEqual(saved.is_private, 0)
		self.assertEqual(saved.get_content(), content)

	def test_staff_still_upload_public_files(self):
		file = self._upload(self.creator, f"a handout {self.hash}".encode(), "handout.txt", is_private=0)
		self.assertEqual(self._stored(file).is_private, 0)

	def test_a_learner_cannot_publish_a_private_file_later(self):
		file = self._upload(self.student, f"later notes {self.hash}".encode(), "later.txt", is_private=1)
		frappe.set_user(self.student.name)
		# A request sends the value as text.
		for value in (0, "0"):
			with self.subTest(value=value):
				saved = self._stored(file)
				saved.is_private = value
				# nosemgrep: lms-unjustified-ignore-permissions - the test is about the value, not the right to save
				saved.save(ignore_permissions=True)
				self.assertEqual(self._stored(file).is_private, 1)

	def test_a_learner_file_keeps_its_content_when_a_private_file_has_its_name(self):
		filename = f"same-name-{self.hash}.txt"
		first = self._upload(self.student, f"first {self.hash}".encode(), filename, is_private=1)
		second = self._insert_public_file(self.student, f"second {self.hash}".encode(), filename)
		saved = self._stored(second)
		self.assertEqual(saved.is_private, 1)
		self.assertNotEqual(saved.file_url, self._stored(first).file_url)
		self.assertEqual(saved.get_content(), f"second {self.hash}")
		self.assertEqual(self._stored(first).get_content(), f"first {self.hash}")

	def test_a_profile_image_is_published_when_a_public_file_has_its_name(self):
		filename = f"portrait-{self.hash}.png"
		taken = self._upload(self.creator, self._picture() + b"staff", filename, is_private=0)
		file = self._upload(self.student, self._picture(), filename, is_private=0)
		self._save_on_profile("user_image", file.file_url)
		saved = self._stored(file)
		self.assertEqual(saved.is_private, 0)
		self.assertNotEqual(saved.file_url, self._stored(taken).file_url)
		self.assertEqual(saved.get_content(), self._picture())
		self.assertEqual(self._stored(taken).get_content(), self._picture() + b"staff")
