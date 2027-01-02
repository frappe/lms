# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_batch_details


class TestBatchDetailsScope(BaseTestUtils):
	"""The public batch page leaves out what only the batch's students or staff use."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.student, cls.visitor = (
			cls._create_user(f"bds-{n}-{hash}@example.com", "Bea", "Tail", ["LMS Student"]).name for n in "ab"
		)
		cls.instructor = cls._create_user(
			f"bds-instr-{hash}@example.com", "Ivy", "Instr", ["Course Creator", "Batch Evaluator"]
		).name
		cls._create_evaluator(cls.instructor)
		cls.course = cls._create_course(f"Batch Details {hash}", instructor=cls.instructor).name
		cls.draft = cls._create_course(f"Batch Details Draft {hash}", instructor=cls.instructor).name
		quiz = cls._create_quiz(cls._create_quiz_questions(), title=f"Batch Details Quiz {hash}")
		batch = cls._create_batch(
			cls.course, instructor=cls.instructor, title=f"Batch Details {hash}", evaluator=cls.instructor
		)
		batch.append("courses", {"course": cls.draft})
		batch.append("assessment", {"assessment_type": "LMS Quiz", "assessment_name": quiz.name})
		batch.save()
		cls.batch = batch.name
		cls._create_batch_enrollment(cls.student, cls.batch)
		frappe.db.set_value("LMS Course", cls.draft, "published", 0)
		frappe.db.set_value("LMS Batch", cls.batch, "zoom_account", "Team Zoom")

	def _details(self, user):
		frappe.set_user(user)
		details = get_batch_details(self.batch)
		courses = {row.course for row in details.courses}
		return courses, len(details.assessments), details.zoom_account

	def test_visitors_see_the_public_part(self):
		for user in ("Guest", self.visitor):
			with self.subTest(user=user):
				self.assertEqual(self._details(user), ({self.course}, 0, None))

	def test_a_student_also_sees_the_courses_and_assessments(self):
		self.assertEqual(self._details(self.student), ({self.course, self.draft}, 1, None))

	def test_staff_see_everything(self):
		self.assertEqual(self._details(self.instructor), ({self.course, self.draft}, 1, "Team Zoom"))
