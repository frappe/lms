# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, getdate

from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import can_evaluate
from lms.lms.doctype.lms_certificate_request.lms_certificate_request import setup_calendar_event
from lms.lms.test_helpers import BaseTestUtils

DOCTYPE = "LMS Certificate Request"


class TestCertificateRequestScope(BaseTestUtils):
	"""A booking belongs to its member, its evaluator and the staff of its course or batch."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)

		def user(prefix, role):
			return cls._create_user(f"crs-{prefix}-{hash}@example.com", prefix, "Test", [role]).name

		cls.student = user("student", "LMS Student")
		cls.instructor, cls.other_instructor = (
			user("instr", "Course Creator"),
			user("instr2", "Course Creator"),
		)
		cls.evaluator, cls.other_evaluator = user("eval", "Batch Evaluator"), user("eval2", "Batch Evaluator")
		cls.batch_instructor = user("batch", "Batch Evaluator")
		cls._create_evaluator(cls.evaluator)
		cls._offer_slots(cls.evaluator, ("10:00:00", "10:30:00"))
		cls._create_evaluator(cls.other_evaluator)
		cls.course = cls._create_course(f"Request Scope {hash}", instructor=cls.instructor).name
		frappe.db.set_value("LMS Course", cls.course, "evaluator", cls.evaluator)
		cls.batch = cls._create_batch(
			cls.course,
			instructor=cls.batch_instructor,
			title=f"Request Scope {hash}",
			evaluator=cls.evaluator,
		).name
		frappe.db.set_value("LMS Batch", cls.batch, "evaluation", 1)
		cls._create_batch_enrollment(cls.student, cls.batch)

	def _request(self, **fields):
		doc = frappe.new_doc(DOCTYPE)
		doc.update(
			{
				"course": self.course,
				"batch_name": self.batch,
				"date": add_days(getdate(), 2),
				"start_time": "10:00:00",
				"end_time": "10:30:00",
				**fields,
			}
		)
		return doc

	def _booking(self):
		frappe.set_user(self.student)
		booking = self._request().insert()
		frappe.set_user("Administrator")
		return booking.name

	def _listed(self, user):
		frappe.set_user(user)
		return frappe.get_list(DOCTYPE, {"course": self.course}, pluck="name")

	def test_the_member_and_the_staff_reach_the_booking(self):
		booking = self._booking()
		self.assertEqual(self._listed(self.student), [booking])
		for user in (self.evaluator, self.instructor, self.batch_instructor):
			with self.subTest(user=user):
				self.assertEqual(self._listed(user), [booking])
				doc = frappe.get_doc(DOCTYPE, booking)
				doc.google_meet_link = f"https://meet.example.com/{user}"
				doc.save()

	def test_other_staff_do_not(self):
		booking = self._booking()
		for user in (self.other_evaluator, self.other_instructor):
			with self.subTest(user=user):
				self.assertEqual(self._listed(user), [])
				doc = frappe.get_doc(DOCTYPE, booking)
				for ptype in ("read", "write", "delete"):
					self.assertFalse(doc.has_permission(ptype), ptype)
				with self.assertRaises(frappe.PermissionError):
					doc.save()
				with self.assertRaises(frappe.PermissionError):
					setup_calendar_event(booking)

	def test_other_staff_book_only_as_a_learner(self):
		for user in (self.other_evaluator, self.other_instructor):
			frappe.set_user(user)
			for member in (self.student, user):
				with self.subTest(user=user, member=member), self.assertRaises(frappe.PermissionError):
					self._request(member=member, evaluator=self.other_evaluator).insert()

	def test_a_booking_cannot_be_moved_to_a_course_of_others(self):
		booking = self._booking()
		other = self._create_course("Request Scope Elsewhere", instructor=self.other_instructor).name
		frappe.set_user(self.instructor)
		doc = frappe.get_doc(DOCTYPE, booking)
		doc.update({"course": other, "batch_name": None})
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_staff_book_for_a_learner(self):
		for hour, user in enumerate((self.instructor, self.batch_instructor), 11):
			with self.subTest(user=user):
				frappe.set_user(user)
				booking = self._request(
					member=self.student, start_time=f"{hour}:00:00", end_time=f"{hour}:30:00"
				).insert()
				self.assertEqual(booking.evaluator, self.evaluator)
				booking.delete()

	def test_an_evaluator_grades_only_what_they_were_assigned(self):
		"""Naming themselves on a booking they file does not make them the evaluator."""
		frappe.set_user(self.other_evaluator)
		with self.assertRaises(frappe.PermissionError):
			self._request(member=self.student, evaluator=self.other_evaluator).insert()
		self.assertFalse(can_evaluate(self.other_evaluator, self.student, self.course, self.batch))
		self.assertTrue(can_evaluate(self.evaluator, self.student, self.course, self.batch))
