# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import json
from unittest.mock import patch

import frappe

from lms.demo.demo_data import clear_demo_data, create_demo_data
from lms.lms.ai import api, course_material, material
from lms.lms.ai.transcripts import Video
from lms.lms.telemetry import demo_course
from lms.lms.test_helpers import BaseTestUtils


class TestAIMaterialGuards(BaseTestUtils):
	"""A course's material is only its authors' files, and its learners' results go with it."""

	def setUp(self):
		super().setUp()
		clear_demo_data()
		self.admin = self._create_user("guards.material@example.com", "Material", "Admin", ["Moderator"])
		self.author = self._create_user("guards.author@example.com", "Course", "Author", ["Course Creator"])
		self.stranger = self._create_user("guards.stranger@example.com", "Some", "One", ["LMS Student"])
		create_demo_data({"email": self.admin.email})
		self.course = demo_course()
		frappe.db.set_value("LMS Course", self.course, "owner", self.author.name)
		self.private = self._file(self.stranger.name, "Salaries.txt")

	def tearDown(self):
		frappe.set_user("Administrator")
		# add_sources keeps reading progress in the cache, which the rollback leaves behind.
		frappe.cache.delete_value(f"{material.READING_CACHE}:{self.course}")
		super().tearDown()

	def _file(self, owner: str, name: str, private: int = 1):
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": name,
				# Distinct content: files with the same bytes share one URL.
				"content": f"{owner} {name} {frappe.generate_hash(length=8)}".encode(),
				"is_private": private,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("File", file.name, "owner", owner)
		return frappe.get_doc("File", file.name)

	def test_a_save_cannot_point_the_course_at_another_users_file(self):
		course = frappe.get_doc("LMS Course", self.course)
		course.source_files = json.dumps({"Salaries": self.private.file_url})
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		course.save(ignore_permissions=True)
		saved = frappe.db.get_value("LMS Course", self.course, "source_files")
		self.assertNotIn("Salaries", json.loads(saved or "{}"))

	def _course_of_someone_else(self):
		return self._create_course(
			title=f"Other Course {frappe.generate_hash(length=6)}", instructor=self.admin.email
		)

	def _link(self, source: str):
		course = frappe.get_doc("LMS Course", self.course)
		course.append("source_courses", {"course": source.name, "document": source.title, "lessons": "{}"})
		# nosemgrep: lms-unjustified-ignore-permissions - the check under test is the author's, run in validate
		course.save(ignore_permissions=True)

	def test_a_save_cannot_link_a_course_the_author_does_not_build(self):
		other = self._course_of_someone_else()
		frappe.set_user(self.author.name)
		with self.assertRaises(frappe.PermissionError):
			self._link(other)

	def test_a_save_links_a_course_the_author_builds(self):
		own = self._course_of_someone_else()
		frappe.db.set_value("LMS Course", own.name, "owner", self.author.name)
		frappe.set_user(self.author.name)
		self._link(own)
		linked = frappe.get_all("LMS Course Source", {"parent": self.course}, pluck="course")
		self.assertIn(own.name, linked)

	def test_a_course_the_author_does_not_build_is_not_read_again(self):
		other = self._course_of_someone_else()
		frappe.set_user(self.author.name)
		with (
			patch.object(course_material, "enqueue_sync") as enqueue,
			self.assertRaises(frappe.PermissionError),
		):
			api.reread_course(self.course, other.name)
		enqueue.assert_not_called()

	def test_a_cited_file_must_be_one_an_author_uploaded(self):
		frappe.db.set_value(
			"LMS Course", self.course, "source_files", json.dumps({"Salaries": self.private.file_url})
		)
		frappe.set_user(self.admin.email)
		with self.assertRaises(frappe.DoesNotExistError):
			api.source_file("Salaries", self.course)

	def test_a_lesson_video_someone_else_kept_private_is_not_heard(self):
		theirs = Video(provider="file", id=self.private.file_url)
		mine = Video(provider="file", id=self._file(self.author.name, "Walkthrough.mp4").file_url)
		self.assertFalse(course_material._may_hear(theirs, self.course))
		self.assertTrue(course_material._may_hear(mine, self.course))
		self.assertTrue(course_material._may_hear(Video(provider="youtube", id="abc"), self.course))

	def test_a_second_file_with_the_same_name_gets_a_name_of_its_own(self):
		pdf = self._file(self.author.name, "Policy.md")
		txt = self._file(self.author.name, "Policy.txt")
		with patch.object(frappe, "enqueue"):
			material.add_sources(self.course, [pdf.file_url])
			material.add_sources(self.course, [txt.file_url])
			material.add_sources(self.course, [pdf.file_url])
		files = json.loads(frappe.db.get_value("LMS Course", self.course, "source_files"))
		self.assertEqual(files, {"Policy": pdf.file_url, "Policy (2)": txt.file_url})

	def test_a_lesson_and_an_enrollment_go_with_their_learners_results(self):
		evidence = frappe.get_all(
			"LMS Lesson Evidence", {"course": self.course}, ["lesson", "enrollment"], limit=1
		)[0]
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		frappe.delete_doc("Course Lesson", evidence.lesson, force=True, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("LMS Lesson Evidence", {"lesson": evidence.lesson}))

		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		frappe.delete_doc("LMS Enrollment", evidence.enrollment, force=True, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("LMS Lesson Evidence", {"enrollment": evidence.enrollment}))

	def test_material_is_never_a_public_file(self):
		public = self._file(self.author.name, "Handbook.md", private=0)
		with patch.object(frappe, "enqueue"), self.assertRaises(frappe.ValidationError):
			material.add_sources(self.course, [public.file_url])
		self.assertNotIn(
			public.file_url, frappe.db.get_value("LMS Course", self.course, "source_files") or ""
		)
