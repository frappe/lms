import frappe
from frappe.client import set_value

from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	grade_submission,
	save_own_submission,
)
from lms.lms.test_helpers import BaseTestUtils


class TestAssignmentSelfGrading(BaseTestUtils):
	"""A student must not be able to grade their own assignment submission."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.student = cls._create_user(f"astud-{hash}@example.com", "Ann", "Student", ["LMS Student"])
		cls.evaluator = cls._create_user(f"aeval-{hash}@example.com", "Eve", "Aluator", ["Batch Evaluator"])
		cls.assignment = cls._create_assignment(title=f"Grade Assignment {hash}")

		# assessment_submission_has_permission requires an evaluator to be tagged on
		# a batch that actually runs this assignment; a bystander role grants nothing.
		course = cls._create_course(title=f"Grade Course {hash}", instructor="Administrator")
		cls._create_evaluator(cls.evaluator.email)
		batch = cls._create_batch(
			course.name,
			title=f"Grade Batch {hash}",
			instructor="Administrator",
			evaluator=cls.evaluator.email,
		)
		batch.append(
			"assessment", {"assessment_type": "LMS Assignment", "assessment_name": cls.assignment.name}
		)
		batch.save()
		# Batch staff grade only the batch's own students.
		cls._create_batch_enrollment(cls.student.name, batch.name)

	def _make_submission(self, user, answer="my submission text"):
		frappe.session.user = user
		try:
			return save_own_submission(self.assignment.name, answer)
		finally:
			frappe.session.user = "Administrator"

	def test_student_cannot_pass_own_submission_on_create(self):
		frappe.session.user = self.student.email
		try:
			submission = {
				"doctype": "LMS Assignment Submission",
				"assignment": self.assignment.name,
				"answer": "my submission text",
				"status": "Pass",
			}
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(submission).insert()
		finally:
			frappe.session.user = "Administrator"
		name = self._make_submission(self.student.email)
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "status"), "Not Graded")

	def test_student_cannot_grade_own_submission_on_update(self):
		name = self._make_submission(self.student.email)
		frappe.session.user = self.student.email
		try:
			doc = frappe.get_doc("LMS Assignment Submission", name)
			doc.status = "Pass"
			doc.comments = "grading myself"
			with self.assertRaises(frappe.PermissionError):
				doc.save()
		finally:
			frappe.session.user = "Administrator"
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "status"), "Not Graded")

	def test_evaluator_can_grade_submission(self):
		name = self._make_submission(self.student.email)
		frappe.session.user = self.evaluator.email
		try:
			doc = frappe.get_doc("LMS Assignment Submission", name)
			doc.status = "Pass"
			doc.save()
		finally:
			frappe.session.user = "Administrator"
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "status"), "Pass")

	def test_enrolled_staff_cannot_grade_their_own_submission(self):
		# C-3: staff hold permlevel-1 write, so an enrolled one passed their own answer.
		staff = self._create_user_with_other_email("Enrolled Evaluator", ["Batch Evaluator"]).name
		batch = frappe.db.get_value("LMS Batch Enrollment", {"member": self.student.name}, "batch")
		self._create_batch_enrollment(staff, batch)
		name = self._make_submission(staff)

		frappe.session.user = staff
		try:
			with self.assertRaises(frappe.PermissionError):
				set_value("LMS Assignment Submission", name, "status", "Pass")
		finally:
			frappe.session.user = "Administrator"

	def test_a_graded_answer_cannot_change(self):
		# C-7: only the page stopped the learner editing a graded answer.
		name = self._make_submission(self.student.email)
		frappe.session.user = self.evaluator.email
		try:
			grade_submission(name, "Pass", "Good.")
		finally:
			frappe.session.user = "Administrator"

		with self.assertRaisesRegex(frappe.ValidationError, "graded"):
			self._make_submission(self.student.email, "a different answer")
