# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe

from lms.lms.doctype.course_evaluator.course_evaluator import get_schedule
from lms.lms.test_helpers import BaseTestUtils


class TestEvaluationScheduleScope(BaseTestUtils):
	"""An evaluator's open slots are for the people who may book one."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.student, cls.visitor = (
			cls._create_user(f"ess-{n}-{hash}@example.com", "Sam", "Slot", ["LMS Student"]).name for n in "ab"
		)
		cls.evaluator, cls.other_evaluator = (
			cls._create_user(f"ess-{n}-{hash}@example.com", "Eve", "Slot", ["Batch Evaluator"]).name
			for n in "cd"
		)
		cls._create_evaluator(cls.evaluator)
		cls._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "Course Creator"])
		cls.course = cls._create_course(f"Evaluation Schedule {hash}").name
		cls._set_evaluator(cls.course, cls.evaluator)
		frappe.db.set_value("LMS Course", cls.course, {"enable_certification": 1, "evaluation": 1})
		cls.batch = cls._create_batch(
			cls.course, title=f"Evaluation Schedule {hash}", evaluator=cls.evaluator
		).name
		frappe.db.set_value("LMS Batch", cls.batch, "evaluation", 1)
		cls._create_batch_enrollment(cls.student, cls.batch)

	def test_people_who_may_book_see_the_slots(self):
		for user in (self.student, self.evaluator):
			for batch in (None, self.batch):
				with self.subTest(user=user, batch=batch):
					frappe.set_user(user)
					self.assertTrue(get_schedule(self.course, batch))

	def test_others_do_not(self):
		for user in (self.visitor, self.other_evaluator):
			for batch in (None, self.batch):
				with self.subTest(user=user, batch=batch), self.assertRaises(frappe.PermissionError):
					frappe.set_user(user)
					get_schedule(self.course, batch)
