from unittest.mock import patch

import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.uploads import frappe_takes_upload_chunks, upload_file
from lms.tests.api.test_upload_zip import UploadRequests


class TestChunkedUploadFile(UploadRequests, BaseTestUtils):
	"""Frappe's upload_file takes no chunks before 17, so Learning's own one does, for the
	learners and course creators who have no desk access yet."""

	upload_method = staticmethod(upload_file)

	def setUp(self):
		super().setUp()
		self.student = self._create_user("upload-student@example.com", "Upload", "Student", ["LMS Student"])
		self.other = self._create_user("upload-other@example.com", "Upload", "Other", ["LMS Student"])
		frappe.cache.delete_keys("rl:lms.lms.uploads.upload_file")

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
