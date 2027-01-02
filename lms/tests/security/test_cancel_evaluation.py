# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, getdate

from lms.lms.api import cancel_evaluation
from lms.lms.test_helpers import BaseTestUtils


class TestCancelEvaluation(BaseTestUtils):
	"""A learner cancels their own booking, and only that booking's calendar event goes."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.student, cls.other_student = (
			cls._create_user(f"cancel-{n}-{hash}@example.com", "Can", "Cel", ["LMS Student"]).name
			for n in "ab"
		)
		cls.evaluator = cls._create_user(
			f"cancel-eval-{hash}@example.com", "Eve", "Eval", ["Batch Evaluator"]
		).name
		cls._create_evaluator(cls.evaluator)
		cls._offer_slots(cls.evaluator, ("10:00:00", "10:30:00"), ("11:00:00", "11:30:00"))
		cls._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "Course Creator"])
		cls.course = cls._create_course(title=f"Cancel {hash}").name
		frappe.db.set_value("LMS Course", cls.course, "evaluator", cls.evaluator)
		for student in (cls.student, cls.other_student):
			cls._create_enrollment(student, cls.course)

	def _book(self, member, start_time):
		frappe.set_user(member)
		booking = frappe.new_doc("LMS Certificate Request")
		booking.update(
			{
				"course": self.course,
				"date": add_days(getdate(), 2),
				"start_time": f"{start_time}:00:00",
				"end_time": f"{start_time}:30:00",
			}
		)
		booking.insert()
		frappe.set_user("Administrator")
		booking.db_set("event", self._create_event(booking).name)
		return booking

	def _create_event(self, booking):
		event = frappe.new_doc("Event")
		event.update(
			{
				"subject": f"Evaluation of {booking.member_name}",
				"starts_on": f"{booking.date} {booking.start_time}",
				"event_participants": [
					{
						"reference_doctype": "User",
						"reference_docname": booking.member,
						"email": booking.member,
					}
				],
			}
		)
		return event.insert()

	def _status(self, booking):
		return frappe.db.get_value(booking.doctype, booking.name, "status")

	def test_only_the_bookings_own_event_is_deleted(self):
		booking = self._book(self.student, 10)
		same_day = self._create_event(booking)

		frappe.set_user(self.student)
		cancel_evaluation(
			{
				"name": booking.name,
				"member": self.student,
				"member_name": booking.member_name,
				"date": str(booking.date),
			}
		)

		self.assertEqual(self._status(booking), "Cancelled")
		self.assertFalse(frappe.db.exists("Event", booking.event))
		self.assertTrue(frappe.db.exists("Event", same_day.name))

	def test_only_the_member_cancels_and_by_name(self):
		self._book(self.student, 10)
		booking = self._book(self.other_student, 11)

		frappe.set_user(self.student)
		for name in (booking.name, ["like", "%"], None, "missing-booking"):
			with self.subTest(name=name), self.assertRaises(frappe.PermissionError):
				cancel_evaluation({"name": name, "member": self.student, "date": str(booking.date)})

		self.assertEqual(self._status(booking), "Upcoming")
		self.assertTrue(frappe.db.exists("Event", booking.event))

	def test_nobody_names_the_event_of_a_booking(self):
		booking = self._book(self.student, 10)
		other = self._create_event(booking)
		booking.reload()
		event = booking.event

		booking.event = other.name
		booking.save()

		self.assertEqual(booking.event, event)
