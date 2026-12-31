import os

import frappe
from frappe.client import insert, set_value
from frappe.utils import get_files_path

from lms.lms.test_helpers import BaseTestUtils

PNG = b"\x89PNG\r\n\x1a\n"


class TestLearnerUploadsStayPrivate(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=8).lower()
		self.learner = self._user("learner", ["LMS Student"])
		self.addCleanup(frappe.set_user, "Administrator")

	def _user(self, name, roles):
		return self._create_user(f"up-{name}-{self.hash}@example.com", name, "User", roles).name

	def _upload(self, user, content=None, name=None, is_private=0):
		frappe.set_user(user)
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": name or f"file-{self.hash}.txt",
				"is_private": is_private,
				"content": content or f"text {self.hash}",
			}
		).insert()
		self._remove_later(file)
		return file

	def _remove_later(self, file):
		path = file.get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

	def test_a_new_file_of_a_learner_is_private(self):
		file = self._upload(self.learner)
		self.assertEqual(file.is_private, 1)
		self.assertTrue(file.file_url.startswith("/private/files/"))
		self.assertEqual(file.get_content(), f"text {self.hash}")
		self.assertFalse(os.path.exists(get_files_path(file.file_name)))

	def test_a_learner_file_from_the_client_api_is_private(self):
		frappe.set_user(self.learner)
		row = insert(
			{
				"doctype": "File",
				"file_name": f"api-{self.hash}.txt",
				"content": f"api {self.hash}",
				"is_private": 0,
			}
		)
		self._remove_later(frappe.get_doc("File", row["name"]))
		self.assertEqual(row["is_private"], 1)
		self.assertFalse(os.path.exists(get_files_path(f"api-{self.hash}.txt")))

	def test_a_learner_file_stays_private_when_it_is_changed(self):
		file = self._upload(self.learner, is_private=1)
		set_value("File", file.name, "is_private", 0)
		self.assertEqual(
			frappe.db.get_value("File", file.name, ["is_private", "file_url"]), (1, file.file_url)
		)
		self.assertTrue(file.exists_on_disk())

	def test_a_row_that_names_a_public_file_leaves_it_public(self):
		public = self._upload(self._user("creator", ["Course Creator"]))
		frappe.set_user(self.learner)
		row = frappe.get_doc({"doctype": "File", "file_url": public.file_url}).insert()
		self.assertEqual((row.file_url, row.is_private), (public.file_url, 0))
		self.assertTrue(public.exists_on_disk())

	def test_staff_and_desk_users_upload_public_files(self):
		users = [
			self._user(role.split()[0], [role]) for role in ("Moderator", "Course Creator", "Batch Evaluator")
		]
		desk_user = self._user("desk", [])
		frappe.db.set_value("User", desk_user, "user_type", "System User")
		for user in [*users, desk_user]:
			with self.subTest(user=user):
				file = self._upload(user, content=user, name=f"{frappe.generate_hash(length=8)}.txt")
				self.assertEqual(file.is_private, 0)
				self.assertTrue(file.file_url.startswith("/files/"))

	def test_a_learner_picture_is_public_as_profile_or_cover_image(self):
		for fieldname in ("user_image", "cover_image"):
			with self.subTest(fieldname=fieldname):
				own = self._upload(self.learner, PNG + fieldname.encode(), f"{fieldname}-{self.hash}.png")
				self.assertEqual(own.is_private, 1)
				set_value("User", self.learner, fieldname, own.file_url)

				url = frappe.db.get_value("User", self.learner, fieldname)
				self.assertTrue(url.startswith("/files/"))
				public = frappe.get_doc("File", {"file_url": url})
				self._remove_later(public)
				self.assertEqual((public.is_private, public.owner), (0, self.learner))
				self.assertTrue(public.exists_on_disk())
				self.assertTrue(own.exists_on_disk())

	def test_a_profile_image_that_is_not_a_picture_is_refused(self):
		for name, content in (("page.png", b"<html>"), ("page.html", PNG)):
			with self.subTest(name=name):
				own = self._upload(self.learner, content + self.hash.encode(), f"{self.hash}-{name}")
				with self.assertRaisesRegex(frappe.ValidationError, "PNG, JPEG, GIF or WebP"):
					set_value("User", self.learner, "user_image", own.file_url)
