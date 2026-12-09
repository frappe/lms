# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""A chapter's SCORM package is its own record and folder: an import cannot point a chapter
at another one, a delete removes only a package no other chapter plays, and a re-upload
never overwrites anything."""

import json
import os
import shutil
import tempfile
import zipfile
from unittest.mock import patch

import frappe
from frappe.model.delete_doc import check_if_doc_is_linked

from lms.lms.course_import_export import import_course_zip
from lms.lms.outline import delete_chapter, upsert_chapter
from lms.lms.scorm import package, serve, storage
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.scorm_helpers import ScormPackageMixin, make_package_zip, make_zip

SCORM_FIELDS = (
	"is_scorm_package",
	"scorm",
	"scorm_package",
	"scorm_package_path",
	"manifest_file",
	"launch_file",
)


class TestImportedChapterScormFields(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=6).lower()
		self.importer = self._create_user(
			f"spc-importer-{self.hash}@example.com", "Im", "Porter", ["System Manager"]
		).name
		self.package = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"spc-{self.hash}.zip",
				"is_private": 1,
				"content": "not a real package",
			}
		).insert()

	def _build_zip(self, chapter):
		path = frappe.get_site_path("private", "files", f"spc-{self.hash}.zip")
		with zipfile.ZipFile(path, "w") as zf:
			zf.writestr(
				"course.json",
				json.dumps(
					{"title": f"SCORM Path Import {self.hash}", "short_introduction": "x", "description": "x"}
				),
			)
			zf.writestr(f"chapters/chapter-{self.hash}.json", json.dumps(chapter))
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return f"/private/files/{os.path.basename(path)}"

	def test_an_imported_chapter_carries_no_scorm_fields(self):
		zip_path = self._build_zip(
			{
				"name": f"ch-{self.hash}",
				"title": f"Imported Chapter {self.hash}",
				"is_scorm_package": 1,
				"scorm": "0123456789abcdef0123",
				"scorm_package": self.package.name,
				"scorm_package_path": "/scorm/someone-elses-course/their-chapter",
				"manifest_file": "/scorm/someone-elses-course/their-chapter/imsmanifest.xml",
				"launch_file": "/scorm/someone-elses-course/their-chapter/index.html",
			}
		)
		frappe.set_user(self.importer)
		course = import_course_zip(zip_path)["course"]
		frappe.set_user("Administrator")

		stored = frappe.db.get_value("Course Chapter", {"course": course}, SCORM_FIELDS, as_dict=True)
		self.assertEqual(
			{field: stored[field] or None for field in SCORM_FIELDS}, dict.fromkeys(SCORM_FIELDS)
		)


class ScormChapterTestBase(ScormPackageMixin, BaseTestUtils):
	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6).lower()
		self.creator = self._create_user(f"spc-c-{hash}@example.com", "Cara", "Creator", ["LMS Instructor"])
		self.course = self._create_course(title=f"SCORM Packages {hash}", instructor=self.creator.name)
		# Extraction is a background job; these cases are about what the request does.
		enqueue = patch("frappe.enqueue")
		self.enqueue = enqueue.start()
		self.addCleanup(enqueue.stop)

	def _folder(self, package):
		return storage.get_package_dir(package)

	def _delete_as_creator(self, chapter):
		frappe.set_user(self.creator.name)
		delete_chapter(chapter)
		frappe.set_user("Administrator")
		# The folder goes once the delete commits.
		frappe.db.after_commit.run()


class TestScormPackageDeletion(ScormChapterTestBase):
	def test_the_chapters_own_package_is_deleted(self):
		package = self._make_package(self.course.name, {"index.html": "x"})
		chapter, _ = self._scorm_chapter(self.course.name, "Own", package.name)
		self._delete_as_creator(chapter.name)
		self.assertFalse(os.path.exists(self._folder(package.name)))
		self.assertFalse(frappe.db.exists("LMS SCORM Package", package.name))

	def test_a_refused_delete_keeps_the_package(self):
		"""on_trash must not remove the package before delete_doc's link check can still refuse."""
		package = self._make_package(self.course.name, {"index.html": "x"})
		chapter, _ = self._scorm_chapter(self.course.name, "Kept", package.name)
		refusal = frappe.LinkExistsError("linked")
		frappe.set_user(self.creator.name)
		with (
			patch("frappe.model.delete_doc.check_if_doc_is_dynamically_linked", side_effect=refusal),
			self.assertRaises(frappe.LinkExistsError),
		):
			delete_chapter(chapter.name)
		frappe.set_user("Administrator")
		self.assertTrue(os.path.isfile(os.path.join(self._folder(package.name), "index.html")))

	def test_a_package_another_chapter_still_plays_survives(self):
		"""Two chapters sharing one migrated folder share one record."""
		package = self._make_package(self.course.name, {"index.html": "x"})
		self._scorm_chapter(self.course.name, "Keeper", package.name)
		leaver, _ = self._scorm_chapter(self.course.name, "Leaver", package.name, idx=2)
		self._delete_as_creator(leaver.name)
		self.assertTrue(os.path.isfile(os.path.join(self._folder(package.name), "index.html")))
		self.assertTrue(frappe.db.exists("LMS SCORM Package", package.name))

	def test_a_symlinked_package_folder_is_left_alone(self):
		package = self._make_package(self.course.name)
		target = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, target, True)
		with open(os.path.join(target, "keep.txt"), "w") as f:
			f.write("canary")
		os.symlink(target, self._folder(package.name))
		self.addCleanup(
			lambda: os.path.islink(self._folder(package.name)) and os.unlink(self._folder(package.name))
		)
		chapter, _ = self._scorm_chapter(self.course.name, "Linked", package.name)
		self._delete_as_creator(chapter.name)
		self.assertTrue(os.path.isfile(os.path.join(target, "keep.txt")))

	def test_a_non_string_chapter_is_rejected_by_the_endpoint(self):
		with self.assertRaises(frappe.FrappeTypeError):
			delete_chapter(["not", "a", "name"])

	def test_a_non_string_chapter_is_rejected_by_the_body(self):
		# The whitelist wrapper coerces first, so only __wrapped__ reaches the guard.
		with self.assertRaises(frappe.ValidationError) as caught:
			delete_chapter.__wrapped__(["not", "a", "name"])
		self.assertIn("does not exist", str(caught.exception))


class TestScormUploads(ScormChapterTestBase):
	"""Every upload gets its own record and folder, named by a random id, so no title, file
	name or second chapter can make two packages share files."""

	def setUp(self):
		super().setUp()
		frappe.set_user(self.creator.name)
		self.file = self._make_file(make_package_zip(), "pkg.zip")
		frappe.set_user("Administrator")

	def _upsert(self, title, file=None, name=None):
		frappe.set_user(self.creator.name)
		try:
			return upsert_chapter(
				title, self.course.name, True, {"name": (file or self.file).name}, name=name
			)
		finally:
			frappe.set_user("Administrator")

	def test_an_upload_is_processing_until_its_job_runs(self):
		chapter = self._upsert("Fresh")
		package = frappe.get_doc("LMS SCORM Package", chapter.scorm)
		self.assertEqual(package.status, "Processing")
		self.assertEqual(package.package_file, self.file.name)
		frappe.db.after_commit.run()
		self.assertEqual(self.enqueue.call_args.kwargs["package"], package.name)

	def test_a_package_the_author_cannot_read_is_refused(self):
		others = self._make_file(make_package_zip(), "someone-elses.zip")
		with self.assertRaises(frappe.PermissionError):
			self._upsert("Borrowed", others)

	def test_a_chapter_is_saved_only_under_its_own_course(self):
		chapter = self._upsert("Own Course")
		other = self._create_course(title=f"SCORM Other {chapter.name}", instructor=self.creator.name)
		frappe.set_user(self.creator.name)
		with self.assertRaises(frappe.CannotChangeConstantError):
			upsert_chapter("Moved", other.name, True, {"name": self.file.name}, name=chapter.name)

	def test_two_chapters_with_the_same_title_get_independent_packages(self):
		first = self._upsert("Test Scorm")
		second = self._upsert("Test Scorm")
		self.assertNotEqual(first.scorm, second.scorm)

	def test_a_rename_keeps_the_package(self):
		chapter = self._upsert("Before")
		self.enqueue.reset_mock()
		renamed = self._upsert("After", name=chapter.name)
		self.assertEqual(renamed.scorm, chapter.scorm)
		self.enqueue.assert_not_called()

	def test_a_re_upload_leaves_a_package_another_chapter_plays(self):
		chapter = self._upsert("Shared")
		other = self._upsert("Sharer")
		frappe.db.set_value("Course Chapter", other.name, "scorm", chapter.scorm)
		frappe.set_user(self.creator.name)
		replacement = self._make_file(make_package_zip("start.html"), "v2.zip")
		self._upsert("Shared", replacement, name=chapter.name)
		self.assertNotEqual(frappe.db.get_value("LMS SCORM Package", chapter.scorm, "status"), "Superseded")

	def test_deleting_a_chapter_deletes_its_package_and_zip_unless_linked_elsewhere(self):
		kept = self._upsert("Kept")
		other = self._upsert("Sharer")
		frappe.db.set_value("Course Chapter", other.name, "scorm", kept.scorm)
		frappe.set_user(self.creator.name)
		dropped = self._upsert("Dropped", self._make_file(make_package_zip("start.html"), "v2.zip"))
		dropped_file = frappe.db.get_value("LMS SCORM Package", dropped.scorm, "package_file")

		frappe.delete_doc("Course Chapter", kept.name)
		frappe.delete_doc("Course Chapter", dropped.name)

		self.assertTrue(frappe.db.exists("LMS SCORM Package", kept.scorm))
		self.assertTrue(frappe.db.exists("File", self.file.name))
		self.assertFalse(frappe.db.exists("LMS SCORM Package", dropped.scorm))
		self.assertFalse(frappe.db.exists("File", dropped_file))

	def _public_zip_of_another_user(self):
		other = self._create_user("spc-other@example.com", "Otto", "Other", ["LMS Instructor"])
		frappe.set_user(other.name)
		file = frappe.get_doc(
			{"doctype": "File", "file_name": "public.zip", "is_private": 0, "content": make_package_zip()}
		).insert()
		frappe.set_user("Administrator")
		return file

	def test_another_users_public_zip_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self._upsert("Borrowed", self._public_zip_of_another_user())

	def test_deleting_a_chapter_keeps_a_zip_its_package_does_not_own(self):
		"""A Moderator may attach any ZIP; deleting the chapter must not delete another user's File."""
		borrowed = self._public_zip_of_another_user()
		moderator = self._create_user("spc-moderator@example.com", "Mona", "Moderator", ["Moderator"])
		frappe.set_user(moderator.name)
		chapter = upsert_chapter("Borrowed", self.course.name, True, {"name": borrowed.name})
		frappe.set_user("Administrator")
		self._delete_as_creator(chapter.name)
		self.assertFalse(frappe.db.exists("LMS SCORM Package", chapter.scorm))
		self.assertTrue(frappe.db.exists("File", borrowed.name))

	def test_a_zip_frappe_refuses_to_delete_stays(self):
		chapter = self._upsert("Refused")

		def refuse_files(doc, *args, **kwargs):
			if doc.doctype == "File":
				raise frappe.LinkExistsError("linked")
			return check_if_doc_is_linked(doc, *args, **kwargs)

		full_path = frappe.get_doc("File", self.file.name).get_full_path()
		with patch("frappe.model.delete_doc.check_if_doc_is_linked", side_effect=refuse_files):
			self._delete_as_creator(chapter.name)
		frappe.db.after_commit.run()
		self.assertFalse(frappe.db.exists("Course Chapter", chapter.name))
		self.assertTrue(frappe.db.exists("File", self.file.name))
		self.assertTrue(os.path.isfile(full_path), "the kept File lost its bytes at commit")

	def test_a_re_upload_keeps_the_old_package_for_a_day_then_removes_it(self):
		"""Tabs already playing the old package keep working until the daily cleanup."""
		chapter = self._upsert("Replace")
		old = chapter.scorm
		old_file = frappe.db.get_value("LMS SCORM Package", old, "package_file")
		os.makedirs(self._folder(old))
		self.addCleanup(shutil.rmtree, self._folder(old), True)
		lesson = frappe.db.get_value("Lesson Reference", {"parent": chapter.name}, "lesson")
		frappe.set_user(self.creator.name)
		replacement = self._make_file(make_package_zip("start.html"), "v2.zip")
		replaced = self._upsert("Replace", replacement, name=chapter.name)

		self.assertNotEqual(replaced.scorm, old)
		frappe.db.after_commit.run()
		self.assertTrue(os.path.isdir(self._folder(old)))
		self.assertEqual(frappe.db.get_value("LMS SCORM Package", old, "status"), "Superseded")
		frappe.set_user(self.creator.name)
		self.assertEqual(serve.check_access(old, [lesson]), lesson, "an open tab lost the old package")
		frappe.set_user("Administrator")

		package.remove_superseded()
		frappe.db.after_commit.run()
		self.assertTrue(frappe.db.exists("LMS SCORM Package", old), "removed before a day had passed")

		frappe.db.set_value(
			"LMS SCORM Package",
			old,
			"modified",
			frappe.utils.add_to_date(None, hours=-25),
			update_modified=False,
		)
		package.remove_superseded()
		frappe.db.after_commit.run()
		self.assertFalse(frappe.db.exists("LMS SCORM Package", old))
		self.assertFalse(frappe.db.exists("File", old_file), "the old ZIP outlived its package")
		self.assertFalse(os.path.exists(self._folder(old)))
		self.assertTrue(frappe.db.exists("LMS SCORM Package", replaced.scorm))

	def test_a_hostile_replacement_is_refused_and_the_working_package_stays(self):
		chapter = self._upsert("Working")
		frappe.set_user(self.creator.name)
		evil = self._make_file(make_zip([("../../evil.html", "<script>pwn</script>")]), "evil.zip")
		with self.assertRaises(frappe.ValidationError):
			self._upsert("Working", evil, name=chapter.name)
		self.assertEqual(frappe.db.get_value("Course Chapter", chapter.name, "scorm"), chapter.scorm)
