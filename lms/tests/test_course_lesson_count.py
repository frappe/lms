# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe

from lms.lms.doctype.lms_course.lms_course import get_course_details
from lms.lms.outline import create_lesson
from lms.lms.test_helpers import BaseTestUtils


class TestCourseLessonCount(BaseTestUtils):
	"""The course page counts the lessons it has now, not the count the hourly job stored."""

	def test_a_lesson_added_in_the_editor_counts_at_once(self):
		author = self._create_user("count.author@example.com", "Count", "Author", ["Course Creator"])
		course = self._create_course(title="Lesson Count Course", instructor=author.name).name
		chapter = self._create_chapter("Lesson Count Chapter", course).name
		self._create_chapter_reference(course, chapter, idx=1)
		frappe.db.set_value("LMS Course", course, "lessons", 0)
		frappe.set_user(author.name)
		self.addCleanup(frappe.set_user, "Administrator")

		create_lesson(chapter, "The first lesson")

		# The stored count follows a change too, not only the hourly job.
		self.assertEqual(frappe.db.get_value("LMS Course", course, "lessons"), 1)
		self.assertEqual(get_course_details(course).lessons, 1)
