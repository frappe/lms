# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""A chapter takes a new SCORM package only from the person who uploaded it."""

import io
import os
import shutil
import zipfile

import frappe

from lms.lms.api import upsert_chapter
from lms.lms.test_helpers import BaseTestUtils

MANIFEST = (
	'<?xml version="1.0"?><manifest xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">'
	'<resource adlcp:scormtype="sco" href="index.html"/></manifest>'
)


class TestScormPackageOwner(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"spo-a-{hash}@example.com", "Ana", "Author", ["Course Creator"])
		cls.co_author = cls._create_user(f"spo-c-{hash}@example.com", "Cal", "League", ["Course Creator"])
		cls.course = cls._create_course(title=f"SCORM Owner {hash}", instructor=cls.author.name)
		cls.course.append("instructors", {"instructor": cls.co_author.name})
		cls.course.save()

	def setUp(self):
		super().setUp()
		self.addCleanup(
			shutil.rmtree, frappe.get_site_path("private", "scorm", self.course.name), ignore_errors=True
		)

	def _package(self, owner):
		content = io.BytesIO()
		with zipfile.ZipFile(content, "w") as archive:
			archive.writestr("index.html", f"<html>{frappe.generate_hash()}</html>")
			archive.writestr("imsmanifest.xml", MANIFEST)
		frappe.set_user(owner.name)
		return (
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
			frappe.get_doc(
				{
					"doctype": "File",
					"file_name": f"{frappe.generate_hash(length=8)}.zip",
					"is_private": 1,
					"content": content.getvalue(),
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _upsert(self, user, package, name=None, title="Package"):
		frappe.set_user(user.name)
		return upsert_chapter(title, self.course.name, True, {"name": package}, name)

	def _extracted(self, chapter):
		path = frappe.get_site_path("private", chapter.scorm_package_path.lstrip("/"), "index.html")
		return open(path).read() if os.path.isfile(path) else None

	def test_another_users_package_is_refused(self):
		package = self._package(self.co_author)
		with self.assertRaises(frappe.PermissionError):
			self._upsert(self.author, package)

		chapter = self._upsert(self.author, self._package(self.author))
		with self.assertRaises(frappe.PermissionError):
			self._upsert(self.author, package, name=chapter.name)

	def test_a_package_named_on_the_chapter_directly_is_not_extracted(self):
		chapter = self._upsert(self.author, self._package(self.author))
		before = self._extracted(chapter)
		foreign = self._package(self.co_author)
		frappe.db.set_value("Course Chapter", chapter.name, "scorm_package", foreign)
		self.assertEqual(self._extracted(self._upsert(self.author, foreign, name=chapter.name)), before)

	def test_a_co_author_can_retitle_the_chapter_and_keep_its_package(self):
		package = self._package(self.author)
		chapter = self._upsert(self.author, package)
		before = self._extracted(chapter)
		renamed = self._upsert(self.co_author, package, name=chapter.name, title="Retitled")
		self.assertEqual((renamed.title, renamed.scorm_package), ("Retitled", package))
		self.assertEqual(self._extracted(renamed), before)
