# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe

from lms.demo.demo_data import clear_demo_data, create_demo_data
from lms.lms.ai import course_learning, learner
from lms.lms.telemetry import demo_course
from lms.lms.test_helpers import BaseTestUtils


class TestResetLesson(BaseTestUtils):
	"""An admin starts one lesson over for a learner; the rest of their course stays."""

	def setUp(self):
		super().setUp()
		clear_demo_data()
		self.admin = self._create_user("reset.admin@example.com", "Reset", "Admin", ["Moderator"])
		create_demo_data({"email": self.admin.email})
		self.course = demo_course()
		self.member = "daniel.okafor@example.com"
		self.enrollment = frappe.db.get_value(
			"LMS Enrollment", {"course": self.course, "member": self.member}
		)
		self.outline = learner.Outline(self.course)

	def _lesson(self, kind: str) -> str:
		return next(row.name for row in self.outline.lessons if self.outline.kind(row.name) == kind)

	def test_one_lesson_starts_over_and_the_course_is_no_longer_passed(self):
		roleplay, lumi = self._lesson("roleplay"), self._lesson("lumi")
		self.assertTrue(frappe.db.get_value("LMS Enrollment", self.enrollment, "passed_on"))

		course_learning.reset_lesson(self.enrollment, roleplay)

		evidence = {"enrollment": self.enrollment}
		self.assertFalse(frappe.db.exists("LMS Lesson Evidence", {**evidence, "lesson": roleplay}))
		self.assertTrue(frappe.db.exists("LMS Lesson Evidence", {**evidence, "lesson": lumi}))
		done = {"member": self.member, "status": "Complete"}
		self.assertFalse(frappe.db.exists("LMS Course Progress", {**done, "lesson": roleplay}))
		self.assertFalse(frappe.db.exists("LMS Course Progress", {**done, "lesson": self.outline.finish()}))
		row = frappe.db.get_value("LMS Enrollment", self.enrollment, ["progress", "passed_on"], as_dict=True)
		self.assertLess(row.progress, 100)
		self.assertFalse(row.passed_on)

	# Guards Lumi recalling what a learner told her after their lesson was started over.
	def test_what_they_told_lumi_goes_with_the_reset(self):
		frappe.db.set_value(
			"LMS Enrollment", self.enrollment, "learner_situations", '["A client shouted at them."]'
		)

		course_learning.reset_lesson(self.enrollment, self._lesson("lumi"))

		self.assertFalse(frappe.db.get_value("LMS Enrollment", self.enrollment, "learner_situations"))

	def test_a_check_starts_over_without_its_attempts(self):
		check = next(row.name for row in self.outline.lessons if self.outline.quiz(row.name))
		quiz = self.outline.quiz(check)

		course_learning.reset_lesson(self.enrollment, check)

		self.assertFalse(frappe.db.exists("LMS Quiz Submission", {"quiz": quiz, "member": self.member}))

	def test_a_lesson_from_another_course_is_refused(self):
		other = self._create_course("Reset Other Course", instructor=self.admin.name)
		chapter = self._create_chapter(None, other.name)
		lesson = self._create_lesson("Reset Other Lesson", chapter.name, other.name)
		with self.assertRaises(frappe.ValidationError):
			course_learning.reset_lesson(self.enrollment, lesson.name)
