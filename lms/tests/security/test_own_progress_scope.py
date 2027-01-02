# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""A Course Creator who takes someone else's course reads their progress there, and only
save_progress writes it."""

import frappe

from lms.lms.doctype.course_lesson.course_lesson import save_progress
from lms.lms.test_helpers import BaseTestUtils


class TestOwnProgressScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"ops-a-{hash}@example.com", "Ann", "Author", ["Course Creator"])
		cls.learner = cls._create_user(f"ops-l-{hash}@example.com", "Lee", "Learner", ["Course Creator"])
		cls._require_no_moderators(cls.author.name, cls.learner.name)
		cls.course, cls.lesson = cls._course_with_lesson(f"Taken {hash}", cls.author)
		cls.own_course, cls.own_lesson = cls._course_with_lesson(f"Own {hash}", cls.learner)
		cls._create_enrollment(cls.learner.name, cls.course)
		cls._create_enrollment(cls.learner.name, cls.own_course)

	@classmethod
	def _course_with_lesson(cls, title, instructor):
		course = cls._create_course(title=title, instructor=instructor.name).name
		chapter = cls._create_chapter(f"{title} chapter", course).name
		cls._create_chapter_reference(course, chapter)
		lesson = cls._create_lesson(f"{title} lesson", chapter, course).name
		cls._create_lesson_reference(chapter, lesson)
		return course, lesson

	def _insert_progress(self, lesson, **values):
		return frappe.get_doc(
			{
				"doctype": "LMS Course Progress",
				"member": self.learner.name,
				"lesson": lesson,
				"status": "Complete",
				**values,
			}
		).insert()

	def test_a_learner_cannot_add_their_own_progress_directly(self):
		frappe.set_user(self.learner.name)
		for course in (None, self.course, self.own_course):
			with self.subTest(course=course), self.assertRaises(frappe.PermissionError):
				self._insert_progress(self.lesson, course=course)

	def test_a_learner_cannot_edit_or_delete_their_own_progress(self):
		frappe.set_user(self.learner.name)
		save_progress(self.lesson)
		progress = frappe.get_doc("LMS Course Progress", {"member": self.learner.name, "lesson": self.lesson})
		progress.check_permission("read")
		progress.status = "Partially Complete"
		with self.assertRaises(frappe.PermissionError):
			progress.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("LMS Course Progress", progress.name)

	def test_an_author_adds_progress_in_their_own_course_only(self):
		frappe.set_user(self.learner.name)
		progress = self._insert_progress(self.own_lesson)
		self.assertEqual(progress.course, self.own_course)

		progress.lesson = self.lesson
		with self.assertRaises(frappe.PermissionError):
			progress.save()
