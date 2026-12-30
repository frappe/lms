# Copyright (c) 2021, FOSS United and Contributors
# See license.txt

import io
import json
import os
import unittest
import zipfile

import frappe

from lms.lms.course_import_export import (
	get_assessments_from_lesson,
	get_course_fields,
	import_course_zip,
	read_json_from_zip,
	replace_assessment_names,
)
from lms.lms.test_helpers import BaseTestUtils

RAW_URL = "https://www.youtube.com/watch?v=htpg8CuD1Ec"


class TestImportExportContentGuards(unittest.TestCase):
	"""Course export/import reads each lesson's EditorJS content. A lesson with
	non-JSON content (e.g. a raw URL pasted into the Desk form) used to 500 the
	whole export. These readers must fail soft. Fixture-free: the non-JSON paths
	never reach the DB.
	"""

	def test_export_carries_the_lesson_locking_setting(self):
		self.assertIn("enforce_lesson_completion", get_course_fields())

	def test_get_assessments_from_lesson_non_json(self):
		# Non-JSON content yields no assessments/questions/test_cases and never hits the DB.
		self.assertEqual(get_assessments_from_lesson(frappe._dict(content=RAW_URL)), ([], [], []))
		self.assertEqual(get_assessments_from_lesson(frappe._dict(content=None)), ([], [], []))

	def test_replace_assessment_names_passes_non_json_through(self):
		# Mutate-and-redump path: unparseable content is returned unchanged, not crashed.
		self.assertEqual(replace_assessment_names(None, RAW_URL), RAW_URL)

	def test_replace_assessment_names_handles_non_object_json(self):
		# Valid JSON that isn't an EditorJS envelope must not raise either.
		self.assertEqual(replace_assessment_names(None, "[1, 2]"), "[1, 2]")

	def test_replace_assessment_names_skips_malformed_blocks(self):
		# Valid EditorJS envelope but the blocks are shaped wrong: a non-dict block, and
		# blocks whose `data` is a truthy non-dict / null. This mutate-and-redump path
		# iterates raw blocks (not via get_editorjs_blocks), so it must skip them itself
		# rather than AttributeError on block.get("data", {}).get(...). No DB is reached
		# because no assessment name is extracted.
		content = frappe.as_json(
			{
				"blocks": [
					"a string",
					{"type": "quiz", "data": "x"},
					{"type": "quiz", "data": None},
					{"type": "paragraph", "data": {"text": "ok"}},
				]
			}
		)
		# Round-trips without raising; the well-formed paragraph is preserved.
		result = replace_assessment_names(None, content)
		self.assertIn("paragraph", result)


class TestReadJsonFromZip(unittest.TestCase):
	def setUp(self):
		buffer = io.BytesIO()
		with zipfile.ZipFile(buffer, "w") as archive:
			archive.writestr("course.json", '{"title": "Course"}')
			archive.writestr("broken.json", "{not json")
		self.zip_file = zipfile.ZipFile(buffer)
		self.addCleanup(self.zip_file.close)

	def _error_logs(self):
		return len(
			frappe.get_all(
				"Error Log", filters={"method": ("like", "Error reading %from ZIP%")}, pluck="name"
			)
		)

	def test_reads_a_member(self):
		self.assertEqual(read_json_from_zip(self.zip_file, "course.json"), {"title": "Course"})

	def test_a_missing_optional_member_is_skipped_without_an_error_log(self):
		before = self._error_logs()
		self.assertIsNone(read_json_from_zip(self.zip_file, "instructors.json"))
		self.assertEqual(self._error_logs(), before)

	def test_an_unreadable_member_is_still_logged(self):
		before = self._error_logs()
		self.assertIsNone(read_json_from_zip(self.zip_file, "broken.json"))
		self.assertEqual(self._error_logs(), before + 1)


class TestImportFindsPeopleByEmail(BaseTestUtils):
	"""An archive from another site names people by that site's user IDs."""

	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=6).lower()
		self.importer = self._create_user(
			f"ie-importer-{self.hash}@example.com", "Im", "Porter", ["Course Creator"]
		)
		self.addCleanup(frappe.set_user, "Administrator")

	def _import(self, instructors, evaluator):
		path = frappe.get_site_path("private", "files", f"import-people-{self.hash}.zip")
		with zipfile.ZipFile(path, "w") as zf:
			course = {
				"title": f"Imported People Course {self.hash}",
				"short_introduction": "x",
				"description": "x",
				"instructors": [{"instructor": row["name"]} for row in instructors],
				"evaluator": evaluator["evaluator"],
			}
			zf.writestr("course.json", json.dumps(course))
			zf.writestr("instructors.json", json.dumps(instructors))
			zf.writestr("evaluator.json", json.dumps(evaluator))
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		frappe.set_user(self.importer.name)
		return frappe.get_doc("LMS Course", import_course_zip(f"/private/files/{os.path.basename(path)}"))

	def test_instructors_and_the_evaluator_are_found_by_email(self):
		author = self._create_user(f"ie-author-{self.hash}@example.com", "Au", "Thor", ["Course Creator"])
		evaluator = self._create_user(f"ie-evaluator-{self.hash}@example.com", "Ev", "Al", ["Course Creator"])
		self._create_evaluator(evaluator.name)

		course = self._import(
			[{"name": "a1b2c3d4e5", "email": author.email}],
			{"evaluator": "f6g7h8i9j0", "email": evaluator.email},
		)

		self.assertIn(author.name, [row.instructor for row in course.instructors])
		self.assertEqual(course.evaluator, evaluator.name)
