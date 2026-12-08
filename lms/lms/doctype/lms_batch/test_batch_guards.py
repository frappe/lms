# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, nowdate

from lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment import enroll_in_batch
from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import submit_feedback
from lms.lms.test_helpers import BaseTestUtils


class TestBatchGuards(BaseTestUtils):
	"""The batch rules a learner or evaluator could step around, with users whose email is not their ID."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user_with_other_email("Guard Instructor", ["Course Creator"]).name
		cls.evaluator = cls._create_user_with_other_email("Guard Evaluator", ["Batch Evaluator"]).name
		cls.learner = cls._create_user_with_other_email("Guard Learner", ["LMS Student"]).name
		cls._require_no_moderators(cls.instructor, cls.evaluator, cls.learner)
		cls.course = cls._create_course(title=f"Guard Course {suffix}", instructor=cls.instructor).name

	def new_batch(self, **fields):
		return frappe.get_doc(
			{
				"doctype": "LMS Batch",
				"title": f"Guard Batch {frappe.generate_hash(length=6)}",
				"start_date": add_days(nowdate(), 3),
				"end_date": add_days(nowdate(), 30),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "Guard",
				"batch_details": "Guard",
				"published": 1,
				"allow_self_enrollment": 1,
				"instructors": [{"instructor": self.instructor}],
				**fields,
			}
		)

	def test_an_evaluator_cannot_wrap_someone_elses_course_in_their_batch(self):
		# D1-4: a batch enrolls its learners in its courses past their price and publishing.
		batch = self.new_batch(instructors=[{"instructor": self.evaluator}]).insert()
		batch.append("courses", {"course": self.course})
		frappe.set_user(self.evaluator)

		with self.assertRaisesRegex(frappe.PermissionError, "not authorized to add"):
			batch.save()

	def test_an_evaluator_cannot_put_someone_elses_quiz_in_their_batch(self):
		# C-4: Batch Evaluators skipped the check, and a batch's staff then read the
		# quiz's answers and review its members' submissions.
		questions = self._create_quiz_questions()
		quiz = self._create_quiz(questions, title=f"Guard Quiz {frappe.generate_hash(length=6)}").name
		batch = self.new_batch(instructors=[{"instructor": self.evaluator}]).insert()
		batch.append("assessment", {"assessment_type": "LMS Quiz", "assessment_name": quiz})
		frappe.set_user(self.evaluator)

		with self.assertRaisesRegex(frappe.PermissionError, "not authorized to add"):
			batch.save()

	def test_a_learner_cannot_enroll_in_an_unpublished_batch(self):
		# D1-9: only the batch page hid the Enroll button.
		batch = self.new_batch(published=0).insert().name
		frappe.set_user(self.learner)

		with self.assertRaisesRegex(frappe.ValidationError, "not open for enrollment"):
			enroll_in_batch(batch)

	def test_a_learner_gives_one_feedback_per_batch(self):
		# D1-12: every extra row counted in the batch's averages.
		batch = self.new_batch().insert().name
		frappe.set_user(self.learner)
		enroll_in_batch(batch)
		submit_feedback(batch, 0.2, 0.2, 0.2, "First")

		with self.assertRaisesRegex(frappe.ValidationError, "already given feedback"):
			submit_feedback(batch, 0.2, 0.2, 0.2, "Again")
