# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""Regressions from #2286 (a4a0a76ad): an LMS Instructor's course archive created users and a
Evaluator Schedule (granting LMS Evaluator) and added test cases to any exercise.
Added for audit findings #2 and #23 on branch fix/course-import-scope. Only a System Manager
imports now; the people an archive names map onto local users."""

import json
import os
import zipfile

import frappe
from frappe.core.doctype.file.utils import get_content_hash

from lms.lms.course_import_export import import_course_from_zip
from lms.lms.test_helpers import BaseTestUtils


class TestCourseImportScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=6).lower()
		cls.importer = cls._create_user(
			f"cis-sm-{cls.hash}@example.com", "Sam", "Importer", ["System Manager"]
		).name
		cls.course_creator = cls._create_user(
			f"cis-cc-{cls.hash}@example.com", "Course", "Creator", ["LMS Instructor"]
		).name
		cls.exercise_author = cls._create_user(
			f"cis-author-{cls.hash}@example.com", "Exercise", "Author", ["LMS Instructor"]
		).name
		cls.moderator = cls._create_user(
			f"cis-mod-{cls.hash}@example.com", "Mod", "Erator", ["Moderator", "LMS Student"]
		).name
		cls.student = cls._create_user(
			f"cis-student-{cls.hash}@example.com", "Stu", "Dent", ["LMS Student"]
		).name

	def _victim_exercise(self):
		frappe.set_user(self.exercise_author)
		exercise = frappe.get_doc(
			{
				"doctype": "LMS Programming Exercise",
				"title": f"Victim Exercise {frappe.generate_hash(length=6)}",
				"language": "Python",
				"problem_statement": "<p>Add two integers.</p>",
				"test_cases": [{"input": "2 3", "expected_output": "5"}],
			}
		).insert()
		frappe.set_user("Administrator")
		return exercise

	def _archive(
		self, instructor=None, evaluator=None, test_case_parent=None, exercise=None, evaluator_fields=None
	):
		tag = frappe.generate_hash(length=6).lower()
		instructor = instructor or self.exercise_author
		instructors = [{"instructor": instructor}]
		course = {
			"title": f"Imported Scope Course {tag}",
			"short_introduction": "x",
			"description": "x",
			"instructors": instructors,
		}
		if evaluator:
			course["evaluator"] = evaluator
		path = frappe.get_site_path("private", "files", f"import-scope-{tag}.zip")
		with zipfile.ZipFile(path, "w") as zf:
			zf.writestr("course.json", json.dumps(course))
			zf.writestr(
				"instructors.json",
				json.dumps([{"name": instructor, "email": instructor, "first_name": "New"}]),
			)
			if evaluator:
				zf.writestr(
					"evaluator.json",
					json.dumps(
						{
							"doctype": "Evaluator Schedule",
							"name": evaluator,
							"evaluator": evaluator,
							**(evaluator_fields or {}),
						}
					),
				)
			if test_case_parent:
				zf.writestr(
					f"assessments/test_cases/tc-{tag}.json",
					json.dumps(
						{
							"doctype": "LMS Test Case",
							"parent": test_case_parent,
							"parenttype": "LMS Programming Exercise",
							"parentfield": "test_cases",
							"input": "1 1",
							"expected_output": "999",
						}
					),
				)
			if exercise:
				zf.writestr(
					f"assessments/lms_programming_exercise_{exercise['name']}.json", json.dumps(exercise)
				)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return f"/private/files/{os.path.basename(path)}"

	def _import(self, zip_path):
		upload = self._upload_as(self.importer, zip_path)
		frappe.set_user(self.importer)
		try:
			return import_course_from_zip(upload.file_url)["course"]
		finally:
			frappe.set_user("Administrator")

	def _new_email(self):
		return f"cis-new-{frappe.generate_hash(length=6).lower()}@example.com"

	def _instructors(self, course):
		return frappe.get_all("Course Instructor", {"parent": course}, pluck="instructor")

	def _is_batch_evaluator(self, user):
		return bool(frappe.db.exists("Has Role", {"parent": user, "role": "LMS Evaluator"}))

	def _upload_as(self, user, zip_path):
		"""With the bytes, as an upload sends them. A File inserted by url alone is
		re-read from disk, and version-16 decodes most ZIPs as text doing so."""
		with open(frappe.get_site_path(zip_path.lstrip("/")), "rb") as f:
			content = f.read()
		frappe.set_user(user)
		try:
			return frappe.get_doc(
				{
					"doctype": "File",
					"file_name": os.path.basename(zip_path),
					"content": content,
					"is_private": 1,
				}
			).insert(ignore_permissions=True)
		finally:
			frappe.set_user("Administrator")

	def _assert_refused(self, user, file_url):
		courses = frappe.db.count("LMS Course")
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				import_course_from_zip(file_url)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("LMS Course"), courses)

	def test_only_a_system_manager_imports(self):
		for user in (self.course_creator, self.moderator):
			with self.subTest(user=user):
				upload = self._upload_as(user, self._archive())
				self._assert_refused(user, upload.file_url)

	def test_a_system_manager_cannot_import_another_users_private_zip(self):
		upload = self._upload_as(self.exercise_author, self._archive(instructor=self.exercise_author))
		self._assert_refused(self.importer, upload.file_url)

	def test_a_system_manager_can_import_a_zip_another_user_uploaded_first(self):
		upload = self._upload_as(self.exercise_author, self._archive(instructor=self.exercise_author))
		with open(frappe.get_site_path(upload.file_url.lstrip("/")), "rb") as f:
			content = f.read()
		frappe.set_user(self.importer)
		try:
			# The same bytes uploaded again: Frappe gives the new File the earlier upload's url.
			reupload = frappe.get_doc(
				{"doctype": "File", "file_name": "course.zip", "content": content, "is_private": 1}
			).insert()
			self.assertEqual(reupload.file_url, upload.file_url)
			course = import_course_from_zip(reupload.file_url)["course"]
		finally:
			frappe.set_user("Administrator")
		self.assertIn(self.exercise_author, self._instructors(course))

	def test_a_planted_content_hash_does_not_hand_over_other_bytes(self):
		other = self._archive(instructor=self.exercise_author)
		with open(frappe.get_site_path(other.lstrip("/")), "rb") as f:
			content = f.read()
		planted = self._upload_as(self.exercise_author, self._archive(instructor=self.exercise_author))
		# The owner sets their row's hash to that of a ZIP someone else will upload.
		frappe.db.set_value("File", planted.name, "content_hash", get_content_hash(content))
		frappe.set_user(self.importer)
		try:
			reupload = frappe.get_doc(
				{"doctype": "File", "file_name": "course.zip", "content": content, "is_private": 1}
			).insert()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(reupload.file_url, planted.file_url)
		self._assert_refused(self.importer, reupload.file_url)

	def test_an_honest_row_beside_a_planted_hash_does_not_hand_over_other_bytes(self):
		other = self._archive(instructor=self.exercise_author)
		with open(frappe.get_site_path(other.lstrip("/")), "rb") as f:
			content = f.read()
		honest = self._upload_as(self.exercise_author, self._archive(instructor=self.exercise_author))
		frappe.share.add("File", honest.name, self.importer, read=1)
		planted = self._upload_as(self.exercise_author, honest.file_url)
		frappe.db.set_value("File", planted.name, "content_hash", get_content_hash(content))
		frappe.set_user(self.importer)
		try:
			reupload = frappe.get_doc(
				{"doctype": "File", "file_name": "course.zip", "content": content, "is_private": 1}
			).insert()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(reupload.file_url, honest.file_url)
		self._assert_refused(self.importer, reupload.file_url)

	def test_a_zip_with_no_uploaded_file_is_refused(self):
		self._assert_refused(self.importer, self._archive())

	def test_an_import_maps_existing_instructors_without_adding_the_importer(self):
		course = self._import(self._archive(instructor=self.exercise_author))

		self.assertEqual(self._instructors(course), [self.exercise_author])

	def test_an_import_cannot_add_test_cases_to_another_authors_exercise(self):
		victim = self._victim_exercise()

		self._import(self._archive(test_case_parent=victim.name))

		cases = frappe.get_all("LMS Test Case", {"parent": victim.name}, pluck="expected_output")
		self.assertEqual(cases, ["5"])

	def test_an_imported_exercise_carries_each_test_case_once(self):
		name = f"cis-ex-{frappe.generate_hash(length=6).lower()}"
		exercise = {
			"doctype": "LMS Programming Exercise",
			"name": name,
			"title": name,
			"language": "Python",
			"problem_statement": "<p>Add two integers.</p>",
			"test_cases": [{"input": "2 3", "expected_output": "5"}],
		}

		self._import(self._archive(test_case_parent=name, exercise=exercise))

		cases = frappe.get_all("LMS Test Case", {"parent": name}, pluck="expected_output")
		self.assertEqual(cases, ["5"])

	def test_an_import_creates_instructors_and_the_evaluator(self):
		new_instructor = self._new_email()
		course = self._import(self._archive(instructor=new_instructor, evaluator=self.student))

		self.assertTrue(frappe.db.exists("User", new_instructor))
		self.assertIn(new_instructor, self._instructors(course))
		self.assertTrue(frappe.db.exists("Evaluator Schedule", self.student))
		self.assertTrue(self._is_batch_evaluator(self.student))
		self.assertEqual(frappe.db.get_value("LMS Course", course, "evaluator"), self.student)

	def test_an_import_skips_an_existing_evaluator(self):
		"""An archived evaluator that already exists is skipped, so its bad schedule can't abort the import."""
		frappe.get_doc({"doctype": "Evaluator Schedule", "evaluator": self.student}).insert(
			ignore_if_duplicate=True
		)
		frappe.get_doc("User", self.student).add_roles("LMS Evaluator")
		archive = self._archive(
			evaluator=self.student,
			evaluator_fields={"unavailable_from": "2026-02-01", "unavailable_to": "2026-01-01"},
		)

		course = self._import(archive)

		self.assertEqual(frappe.db.get_value("LMS Course", course, "evaluator"), self.student)
		self.assertFalse(frappe.db.get_value("Evaluator Schedule", self.student, "unavailable_from"))

	def test_an_ambiguous_person_is_skipped_and_reported(self):
		"""The archive's username belongs to someone here with another email: do not guess."""
		username = f"cis-student-{self.hash}"
		frappe.db.set_value("User", self.student, "username", username)
		zip_path = self._archive(instructor=self._new_email())
		path = frappe.get_site_path(zip_path.lstrip("/"))
		with zipfile.ZipFile(path) as zf:
			members = {name: zf.read(name) for name in zf.namelist()}
		person = json.loads(members["instructors.json"])[0] | {"username": username}
		members["instructors.json"] = json.dumps([person])
		with zipfile.ZipFile(path, "w") as zf:
			for name, content in members.items():
				zf.writestr(name, content)

		upload = self._upload_as(self.importer, zip_path)
		frappe.set_user(self.importer)
		try:
			result = import_course_from_zip(upload.file_url)
		finally:
			frappe.set_user("Administrator")

		self.assertFalse(frappe.db.exists("User", {"email": person["email"]}))
		self.assertNotIn(self.student, self._instructors(result["course"]))
		self.assertEqual(
			[(skipped["email"], skipped["username"]) for skipped in result["skipped_people"]],
			[(person["email"], username)],
		)
