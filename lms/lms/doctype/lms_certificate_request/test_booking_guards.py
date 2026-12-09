# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from lms.lms.doctype.evaluator_schedule.evaluator_schedule import get_evaluator_details, get_schedule
from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import grade_evaluation
from lms.lms.doctype.lms_certificate_request.lms_certificate_request import (
	cancel_evaluation,
	mark_past_evals_awaiting_result,
	request_evaluation,
	schedule_meeting,
)
from lms.lms.test_helpers import BaseTestUtils

MODULE = "lms.lms.doctype.lms_certificate_request.lms_certificate_request"


class TestBookingGuards(BaseTestUtils):
	"""The booking rules a learner or evaluator could step around, with users whose email is not their ID."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		cls.evaluator = cls._create_user_with_other_email("Booking Evaluator", ["LMS Evaluator"]).name
		cls.other_evaluator = cls._create_user_with_other_email("Other Evaluator", ["LMS Evaluator"]).name
		cls.learner = cls._create_user_with_other_email("Booking Learner", ["LMS Student"]).name
		cls.other_learner = cls._create_user_with_other_email("Other Learner", ["LMS Student"]).name
		cls.instructor = cls._create_user_with_other_email("Booking Instructor", ["LMS Instructor"]).name
		cls.moderator = cls._create_user_with_other_email("Booking Moderator", ["Moderator"]).name
		cls._require_no_moderators(
			cls.evaluator, cls.other_evaluator, cls.learner, cls.other_learner, cls.instructor
		)
		cls._create_evaluator(cls.evaluator)
		cls._create_evaluator(cls.other_evaluator)
		cls._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor"])
		cls.course = cls._create_course(title=f"Booking Course {suffix}").name
		cls._set_evaluator(cls.course, cls.evaluator)
		frappe.db.set_value("LMS Course", cls.course, "evaluation", 1)
		for learner in (cls.learner, cls.other_learner):
			cls._create_enrollment(learner, cls.course)

	def book(self, variant=0, **fields):
		date, start_time, end_time = self._evaluator_slot(variant)
		values = {"course": self.course, "date": date, "start_time": start_time, "end_time": end_time}
		return request_evaluation(**{**values, **fields})

	def test_a_learner_books_only_the_evaluators_free_future_slots(self):
		# D2-8: the picker was the only place these rules lived.
		date, start_time, end_time = self._evaluator_slot(0)
		frappe.set_user(self.learner)
		with self.assertRaisesRegex(frappe.ValidationError, "Pick one of"):
			self.book(start_time="03:00:00", end_time="11:00:00")
		with self.assertRaisesRegex(frappe.ValidationError, "past slots"):
			self.book(date=add_days(nowdate(), -7))

		frappe.set_user(self.other_learner)
		self.book()
		frappe.set_user("Administrator")
		with self.assertRaisesRegex(frappe.ValidationError, "already booked"):
			# A start inside another booking, not only an equal one.
			frappe.get_doc(
				{
					"doctype": "LMS Certificate Request",
					"member": self.learner,
					"course": self.course,
					"date": date,
					"start_time": f"{start_time[:2]}:30:00",
					"end_time": end_time,
				}
			).insert()

	def test_a_learner_cannot_book_a_paid_certificate_they_did_not_buy(self):
		# D2-6: only the certification page hid the booking button.
		frappe.db.set_value("LMS Course", self.course, "paid_certificate", 1)
		frappe.set_user(self.learner)
		with self.assertRaisesRegex(frappe.PermissionError, "Purchase the certificate"):
			self.book()

	def test_a_learner_books_only_through_their_own_batch(self):
		# D2-7: the batch picked the evaluator and the deadline, and was never checked.
		batch = self._create_batch(
			self.course, title=f"Booking Batch {frappe.generate_hash(length=6)}", evaluator=self.evaluator
		)
		frappe.set_user(self.learner)
		with self.assertRaisesRegex(frappe.PermissionError, "not enrolled in this batch"):
			self.book(batch=batch.name)

	def test_a_course_without_an_evaluator_offers_and_books_nothing(self):
		# D2-13: both crashed on the missing Evaluator Schedule.
		frappe.db.delete("LMS Role Assignment", {"parenttype": "LMS Course", "parent": self.course})
		frappe.set_user(self.learner)
		self.assertEqual(get_schedule(self.course), [])
		with self.assertRaisesRegex(frappe.ValidationError, "no evaluator"):
			self.book()

	def test_a_revoked_grader_is_no_longer_offered_or_booked(self):
		revoked = self._create_user_with_other_email("Revoked Evaluator", ["LMS Evaluator"]).name
		self._create_evaluator(revoked)
		course = self._create_course(title=f"Revoked Grader {frappe.generate_hash(length=6)}").name
		self._set_evaluator(course, revoked)
		frappe.db.set_value("LMS Course", course, "evaluation", 1)
		self._create_enrollment(self.learner, course)
		frappe.get_doc("User", revoked).remove_roles("LMS Evaluator")

		frappe.set_user(self.learner)
		self.assertEqual(get_schedule(course), [])
		with self.assertRaisesRegex(frappe.ValidationError, "no evaluator"):
			self.book(course=course)
		# Staff naming the evaluator outright are refused too.
		frappe.set_user(self.moderator)
		date, start_time, end_time = self._evaluator_slot(0)
		request = {"member": self.learner, "course": course, "evaluator": revoked}
		with self.assertRaisesRegex(frappe.ValidationError, "can no longer grade"):
			frappe.get_doc(
				{
					"doctype": "LMS Certificate Request",
					"date": date,
					"start_time": start_time,
					"end_time": end_time,
					**request,
				}
			).insert()

	def test_cancelling_drops_only_the_evaluations_own_event(self):
		# D2-1, D2-2: events were picked by the caller's date and name, and the linked one
		# could not be deleted, which left the request Upcoming after Google cancelled it.
		frappe.set_user(self.learner)
		request = self.book()
		frappe.set_user("Administrator")
		event = self.new_event("Evaluation")
		live_class = self.new_event("Live class")
		frappe.db.set_value("LMS Certificate Request", request, "event", event)

		frappe.set_user(self.other_learner)
		with self.assertRaises(frappe.PermissionError):
			cancel_evaluation(request)

		frappe.set_user(self.learner)
		with patch(f"{MODULE}.cancel_google_event") as cancel_google_event:
			cancel_evaluation(request)
		cancel_google_event.assert_called_once()
		stored = frappe.db.get_value("LMS Certificate Request", request, ["status", "event"], as_dict=True)
		self.assertEqual((stored.status, stored.event), ("Cancelled", None))
		self.assertFalse(frappe.db.exists("Event", event))
		self.assertTrue(frappe.db.exists("Event", live_class))
		with self.assertRaisesRegex(frappe.ValidationError, "Only an upcoming"):
			cancel_evaluation(request)

	def new_event(self, subject):
		event = frappe.get_doc({"doctype": "Event", "subject": subject, "starts_on": f"{nowdate()} 10:00"})
		return event.insert().name

	def test_moving_a_booking_moves_its_open_evaluation(self):
		# D2-9: the evaluation kept the old evaluator and slot.
		frappe.set_user(self.learner)
		request = frappe.get_doc("LMS Certificate Request", self.book())
		frappe.set_user("Administrator")
		evaluation = frappe.get_doc(
			{
				"doctype": "LMS Certificate Evaluation",
				"member": self.learner,
				"course": self.course,
				"evaluator": self.evaluator,
				"date": request.date,
				"start_time": request.start_time,
				"status": "Pending",
			}
		).insert()

		date, start_time, end_time = self._evaluator_slot(1)
		request.update(
			{"evaluator": self.other_evaluator, "date": date, "start_time": start_time, "end_time": end_time}
		)
		request.save()

		evaluation.reload()
		self.assertEqual((evaluation.evaluator, str(evaluation.date)), (self.other_evaluator, date))

	def test_only_the_requests_staff_schedule_its_meeting(self):
		# D2-11: any LMS Evaluator could put a meeting on another evaluator's calendar.
		frappe.set_user(self.learner)
		request = self.book()
		frappe.set_user(self.other_evaluator)
		with self.assertRaises(frappe.PermissionError):
			schedule_meeting(request)
		with self.assertRaises(frappe.DoesNotExistError):
			schedule_meeting("no-such-request")

	def test_a_learner_sees_only_the_free_slots_of_a_course_they_may_book(self):
		frappe.set_user(self.other_learner)
		booked = self.book()
		frappe.set_user(self.learner)
		slots = [slot for day in get_schedule(self.course) for slot in day["slots"]]
		self.assertTrue(slots)
		self.assertLessEqual(
			set().union(*slots),
			{
				"date",
				"day",
				"start_time",
				"end_time",
				"display_start_time",
				"display_end_time",
				"display_end_date",
			},
		)
		taken = frappe.db.get_value("LMS Certificate Request", booked, ["date", "start_time"])
		self.assertNotIn(
			(str(taken[0]), str(taken[1])), {(slot["date"], str(slot["start_time"])) for slot in slots}
		)

		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			get_schedule(self.course)
		frappe.db.set_value("LMS Course", self.course, "published", 0)
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			get_schedule(self.course)

	def test_only_the_evaluator_and_moderators_read_an_evaluators_schedule(self):
		for user, may_read in (
			(self.evaluator, True),
			(self.moderator, True),
			(self.other_evaluator, False),
			(self.instructor, False),
			(self.learner, False),
		):
			with self.subTest(user=user):
				frappe.set_user(user)
				if may_read:
					self.assertTrue(get_evaluator_details(self.evaluator)["slots"]["schedule"])
				else:
					self.assertRaises(frappe.PermissionError, get_evaluator_details, self.evaluator)
				# REST and Desk: only Moderators hold an Evaluator Schedule DocPerm, so not even its own evaluator.
				readable = frappe.has_permission("Evaluator Schedule", "read", self.evaluator, user=user)
				self.assertEqual(readable, user == self.moderator)

	def test_a_passed_ungraded_booking_awaits_its_result_until_graded(self):
		frappe.set_user(self.learner)
		request = self.book()
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Certificate Request", request, "date", add_days(nowdate(), -1))
		mark_past_evals_awaiting_result()
		self.assertEqual(frappe.db.get_value("LMS Certificate Request", request, "status"), "Awaiting Result")

		frappe.set_user(self.evaluator)
		grade_evaluation(request, "Fail", rating=2)
		self.assertEqual(frappe.db.get_value("LMS Certificate Request", request, "status"), "Completed")
