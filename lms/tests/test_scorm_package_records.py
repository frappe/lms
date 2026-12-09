# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""The patch that gives every SCORM chapter an LMS SCORM Package and moves its folder from
private/scorm/<course>/<folder> to private/scorm/<package-id>, against a temp site folder."""

import hashlib
import io
import os
import tarfile
import tempfile
import unicodedata
import zipfile
from unittest.mock import patch

import frappe

from lms.lms.scorm import storage
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0 import scorm_package_records as patch_module
from lms.tests.scorm_helpers import make_package_zip

LAUNCH = "Mini Game Giải Ô Chữ (SIze 16_9) - Storyline output/launcher.html"


class TestScormPackageRecords(BaseTestUtils):
	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		instructor = self._create_user(f"spr-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"])
		self.course = self._create_course(title=f"SCORM Migration {hash}", instructor=instructor.name).name
		self._tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self._tmp.cleanup)
		for folder in ("private/files", "public/files", "private/scorm"):
			os.makedirs(os.path.join(self._tmp.name, folder))
		patches = {
			"site_path": patch.object(frappe.local, "site_path", self._tmp.name),
			# The patch commits per chapter; here the test's own rollback undoes it.
			"commit": patch.object(frappe.db, "commit"),
			"rollback": patch.object(frappe.db, "rollback"),
			"enqueue": patch.object(frappe, "enqueue"),
			"print": patch.object(patch_module, "print", create=True),
		}
		for name, patcher in patches.items():
			setattr(self, name, patcher.start())
		self.patchers = patches.values()

	def tearDown(self):
		# Before the savepoint rollback, which needs the real frappe.db.rollback.
		for patcher in self.patchers:
			patcher.stop()
		super().tearDown()

	def _folder(self, name, files):
		for relpath, body in files.items():
			path = os.path.join(self._tmp.name, "private", "scorm", self.course, name, relpath)
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path, "w") as f:
				f.write(body)

	def _chapter(self, title, folder, launch="index.html", zip_file=None, prefix="/scorm"):
		chapter = self._create_chapter(title, self.course)
		path = f"{prefix}/{self.course}/{folder}"
		frappe.db.set_value(
			"Course Chapter",
			chapter.name,
			{
				"is_scorm_package": 1,
				"scorm_package": zip_file,
				"scorm_package_path": path,
				"manifest_file": f"{path}/imsmanifest.xml",
				"launch_file": f"{path}/{launch}",
			},
		)
		return chapter.name

	def _zip_file(self):
		return frappe.get_doc(
			{"doctype": "File", "file_name": "pkg.zip", "is_private": 1, "content": make_package_zip()}
		).insert()

	def _package_of(self, chapter):
		name = frappe.db.get_value("Course Chapter", chapter, "scorm")
		return frappe.get_doc("LMS SCORM Package", name) if name else None

	def test_an_old_folder_moves_into_its_record_with_its_launch_path_as_stored(self):
		launch = f"{LAUNCH}?content=playing"
		self._folder("Test Scorm", {LAUNCH: "<p>vn</p>", "imsmanifest.xml": "<manifest/>"})
		chapter = self._chapter("Test Scorm", "Test Scorm", launch, self._zip_file().name)

		patch_module.execute()

		package = self._package_of(chapter)
		self.assertEqual(package.status, "Ready")
		self.assertEqual(package.launch_path, launch)
		self.assertEqual(package.legacy_path, f"/scorm/{self.course}/Test Scorm")
		self.assertTrue(os.path.isfile(os.path.join(storage.get_package_dir(package.name), LAUNCH)))
		self.assertFalse(
			os.path.exists(os.path.join(storage.get_root(), self.course)), "empty course folder kept"
		)

	def test_chapters_sharing_a_folder_share_one_record(self):
		self._folder("Test Scorm", {"index.html": "x"})
		first = self._chapter("Test Scorm", "Test Scorm", zip_file=self._zip_file().name)
		second = self._chapter("Test Scorm", "Test Scorm")

		patch_module.execute()

		self.assertEqual(self._package_of(first).name, self._package_of(second).name)

	def test_a_folder_without_its_zip_is_repacked_into_a_private_file(self):
		self._folder("No Zip", {"index.html": "<p>kept</p>"})
		chapter = self._chapter("No Zip", "No Zip")

		patch_module.execute()

		package = self._package_of(chapter)
		self.assertEqual(package.status, "Ready")
		file = frappe.get_doc("File", package.package_file)
		self.assertTrue(file.is_private)
		with zipfile.ZipFile(io.BytesIO(file.get_content())) as archive:
			self.assertEqual(archive.read("index.html"), b"<p>kept</p>")

	def test_a_package_larger_than_a_chunk_is_repacked_and_hashed_without_reading_it_whole(self):
		body = os.urandom(storage.CHUNK_BYTES * 3 + 7)
		self._folder("Big", {"index.html": "x"})
		with open(
			os.path.join(self._tmp.name, "private", "scorm", self.course, "Big", "media.bin"), "wb"
		) as f:
			f.write(body)
		chapter = self._chapter("Big", "Big")

		with patch("frappe.core.doctype.file.file_v1.FileV1._read_content", side_effect=AssertionError):
			patch_module.execute()
			patch_module.execute()

		package = self._package_of(chapter)
		self.assertEqual(package.status, "Ready")
		file = frappe.get_doc("File", package.package_file)
		with open(file.get_full_path(), "rb") as f:
			stored = f.read()
		self.assertEqual(package.sha256, hashlib.sha256(stored).hexdigest())
		self.assertEqual(file.content_hash, hashlib.md5(stored, usedforsecurity=False).hexdigest())
		self.assertEqual(file.file_size, len(stored))
		with zipfile.ZipFile(io.BytesIO(stored)) as archive:
			self.assertEqual(archive.read("media.bin"), body)
		self.assertEqual(frappe.db.count("File", {"file_url": file.file_url}), 1)

	def test_a_moved_folders_zip_is_hashed_through_its_storage_driver(self):
		"""A File on a remote driver has no full path, so the hash must not ask for one."""
		self._folder("Remote", {"index.html": "x"})
		zip_file = self._zip_file()
		content = zip_file.get_content()
		chapter = self._chapter("Remote", "Remote", zip_file=zip_file.name)

		with (
			patch.object(storage, "get_disk_path", return_value=None),
			patch.object(storage, "open_stored_bytes", side_effect=lambda file: io.BytesIO(content)) as read,
		):
			patch_module.execute()

		read.assert_called_once()
		package = self._package_of(chapter)
		self.assertEqual(package.status, "Ready")
		self.assertEqual(package.sha256, hashlib.sha256(content).hexdigest())

	def test_a_chapter_pointing_into_another_courses_folder_is_logged_for_a_re_upload(self):
		chapter = self._chapter("Borrowed", "Borrowed")
		borrowed = "/scorm/other-course/Borrowed"
		frappe.db.set_value("Course Chapter", chapter, "scorm_package_path", borrowed)

		with patch.object(frappe, "log_error") as log_error:
			patch_module.execute()

		self.assertEqual(self._package_of(chapter).status, "Missing")
		logged = [str(call.args) for call in log_error.call_args_list]
		self.assertTrue(any(chapter in entry and borrowed in entry for entry in logged), logged)
		self.assertTrue(any("uploaded again" in entry for entry in logged), logged)

	def test_a_chapter_pointing_into_another_courses_folder_with_a_zip_is_logged_as_rebuilt(self):
		chapter = self._chapter("Borrowed", "Borrowed", zip_file=self._zip_file().name)
		frappe.db.set_value("Course Chapter", chapter, "scorm_package_path", "/scorm/other-course/Borrowed")

		with patch.object(frappe, "log_error") as log_error:
			patch_module.execute()

		self.assertEqual(self._package_of(chapter).status, "Processing")
		titles = [call.args[0] for call in log_error.call_args_list]
		self.assertIn(f"SCORM migration: chapter {chapter} is rebuilt from its ZIP", titles)
		self.assertFalse(any("uploaded again" in title for title in titles), titles)

	def test_a_missing_folder_is_extracted_again_from_its_zip(self):
		chapter = self._chapter("Gone", "Gone", zip_file=self._zip_file().name)

		patch_module.execute()

		package = self._package_of(chapter)
		self.assertEqual(package.status, "Processing")
		self.assertEqual(self.enqueue.call_args.kwargs["package"], package.name)

	def test_a_package_with_neither_folder_nor_zip_is_marked_missing(self):
		chapter = self._chapter("Lost", "Lost")
		patch_module.execute()
		self.assertEqual(self._package_of(chapter).status, "Missing")

	def test_a_files_scorm_url_and_an_nfd_folder_are_found(self):
		folder = "Giải"
		self._folder(unicodedata.normalize("NFD", folder), {"index.html": "x"})
		chapter = self._chapter(folder, unicodedata.normalize("NFC", folder), prefix="/files/scorm")

		patch_module.execute()

		package = self._package_of(chapter)
		self.assertEqual(package.status, "Ready")
		self.assertEqual(package.launch_path, "index.html")
		self.assertEqual(package.legacy_path, f"/scorm/{self.course}/{folder}")

	def test_a_second_run_changes_nothing(self):
		self._folder("Once", {"index.html": "x"})
		chapter = self._chapter("Once", "Once", zip_file=self._zip_file().name)
		patch_module.execute()
		first = self._package_of(chapter).as_dict()

		patch_module.execute()

		self.assertEqual(self._package_of(chapter).as_dict(), first)
		self.assertEqual(frappe.db.count("LMS SCORM Package", {"course": self.course}), 1)

	def test_a_run_that_stopped_after_the_record_resumes_the_move(self):
		self._folder("Resume", {"index.html": "x"})
		chapter = self._chapter("Resume", "Resume", zip_file=self._zip_file().name)
		row = frappe.db.get_value("Course Chapter", chapter, patch_module.CHAPTER_FIELDS, as_dict=True)
		record = patch_module.create_record(row, f"/scorm/{self.course}/Resume")

		patch_module.execute()

		self.assertEqual(self._package_of(chapter).name, record.name)
		self.assertEqual(self._package_of(chapter).status, "Ready")

	def test_the_old_folders_are_backed_up_once_before_anything_moves(self):
		self._folder("Backed Up", {"index.html": "x"})
		self._chapter("Backed Up", "Backed Up", zip_file=self._zip_file().name)

		patch_module.execute()

		backup = os.path.join(self._tmp.name, "private", "files", patch_module.BACKUP_NAME)
		with tarfile.open(backup) as tar:
			self.assertIn(f"private/scorm/{self.course}/Backed Up/index.html", tar.getnames())
		modified = os.path.getmtime(backup)
		patch_module.backup()
		self.assertEqual(os.path.getmtime(backup), modified)

	def test_a_failed_chapter_is_logged_the_rest_migrate_and_the_patch_raises(self):
		self._folder("Fine", {"index.html": "x"})
		broken = self._chapter("Broken", "Broken")
		fine = self._chapter("Fine", "Fine", zip_file=self._zip_file().name)
		real_migrate = patch_module.migrate

		def migrate(chapter):
			if chapter.name == broken:
				raise OSError("disk went away")
			return real_migrate(chapter)

		with (
			patch.object(patch_module, "migrate", migrate),
			patch.object(frappe, "log_error") as log_error,
			self.assertRaisesRegex(frappe.ValidationError, broken),
		):
			patch_module.execute()

		self.assertTrue(any(broken in str(call.args) for call in log_error.call_args_list))
		self.assertEqual(self._package_of(fine).status, "Ready")
