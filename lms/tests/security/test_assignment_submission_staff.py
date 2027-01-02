# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe

from lms.lms.permissions import can_grade_own_submission
from lms.lms.test_helpers import BaseTestUtils


class TestAssignmentSubmissionStaff(BaseTestUtils):
	"""Staff act on the submissions they review and grade their own only where they are staff; an answer stays
	as it was graded."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)

		def user(prefix, roles):
			return cls._create_user(f"ass-{prefix}-{hash}@example.com", prefix.title(), "Staff", roles).name

		cls.learner = user("learner", ["LMS Student"])
		cls.instructor = user("instructor", ["Course Creator"])
		cls.evaluator = user("evaluator", ["Batch Evaluator"])
		cls.moderator = user("moderator", ["Moderator"])
		cls.strangers = (user("creator", ["Course Creator"]), user("grader", ["Batch Evaluator"]))
		cls._create_evaluator(cls.evaluator)
		cls.assignment = cls._create_assignment(title=f"Staff Assignment {hash}").name
		course = cls._create_course(title=f"Staff Course {hash}", instructor=cls.instructor).name
		batch = cls._create_batch(
			course, title=f"Staff Batch {hash}", instructor=cls.instructor, evaluator=cls.evaluator
		)
		batch.append("assessment", {"assessment_type": "LMS Assignment", "assessment_name": cls.assignment})
		batch.save()
		cls._create_batch_enrollment(cls.learner, batch.name)
		cls.batch = batch.name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _submit(self, user, member=None, **values):
		frappe.set_user(user)
		return frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": self.assignment,
				"member": member or user,
				"answer": "My answer",
				**values,
			}
		).insert()

	def _change(self, user, name, **values):
		frappe.set_user(user)
		return frappe.get_doc("LMS Assignment Submission", name).update(values).save()

	def test_staff_file_only_what_they_review(self):
		for user in self.strangers:
			for member in (user, self.learner):
				with self.subTest(user=user, member=member), self.assertRaises(frappe.PermissionError):
					self._submit(user, member)
		self.assertEqual(self._submit(self.evaluator, self.learner, status="Pass").status, "Pass")

	def test_staff_grade_their_own_where_they_are_staff(self):
		for user in (self.instructor, self.evaluator, self.moderator, "Administrator"):
			with self.subTest(user=user):
				own = self._submit(user)
				self.assertEqual(self._change(user, own.name, status="Pass").status, "Pass")

	def test_an_evaluator_without_the_role_does_not_grade_their_own(self):
		frappe.set_user(self.evaluator)
		self.assertTrue(can_grade_own_submission("LMS Assignment", self.assignment))
		frappe.set_user("Administrator")
		frappe.get_doc("User", self.evaluator).remove_roles("Batch Evaluator")
		frappe.set_user(self.evaluator)
		self.assertFalse(can_grade_own_submission("LMS Assignment", self.assignment))

	def test_staff_elsewhere_do_not_grade_their_own(self):
		"""A course of one's own that shares the assignment grants nothing in the batch taken."""
		both = self._create_user(
			f"ass-both-{frappe.generate_hash(length=6)}@example.com",
			"Both",
			"Staff",
			["Course Creator", "Batch Evaluator"],
		).name
		course = self._create_course(title=f"Own {frappe.generate_hash(length=6)}", instructor=both).name
		self._place_in_lesson(course, "LMS Assignment", self.assignment)
		self._create_batch_enrollment(both, self.batch)
		own = self._submit(both)
		with self.assertRaisesRegex(frappe.PermissionError, "your own submission"):
			self._change(both, own.name, status="Pass")
		with self.assertRaises(frappe.PermissionError):
			self._change(both, own.name, status="Pass", member=self.learner)

	def test_a_graded_answer_does_not_change(self):
		name = self._submit(self.learner).name
		self._change(self.learner, name, answer="Second answer")
		self._change(self.evaluator, name, status="Pass", comments="Good")
		frappe.set_user("Administrator")
		other = self._create_assignment(title=f"Other {frappe.generate_hash(length=6)}").name
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.append("assessment", {"assessment_type": "LMS Assignment", "assessment_name": other})
		batch.save()
		for field, value in (
			("answer", "Third answer"),
			("assignment_attachment", "/files/third.pdf"),
			("assignment", other),
		):
			with self.subTest(field=field), self.assertRaisesRegex(frappe.ValidationError, "is graded"):
				self._change(self.learner, name, **{field: value})

		self._change(self.evaluator, name, comments="Very good")
		self._change(self.evaluator, name, status="Not Graded")
		self.assertIn("Third", self._change(self.learner, name, answer="Third answer").answer)
