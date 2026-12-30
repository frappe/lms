from unittest.mock import MagicMock, call, patch
from urllib.parse import parse_qs, urlsplit

import frappe
import frappe.client
from frappe.email.doctype.notification.notification import get_context
from frappe.tests import UnitTestCase
from frappe.utils import add_days, getdate, nowdate, to_timedelta

from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import grade_evaluation
from lms.lms.evaluations.availability import (
	get_evaluator_details,
	get_schedule,
	save_evaluator_availability,
)
from lms.lms.evaluations.google_calendar import EVALUATOR_CALENDAR_CACHE
from lms.lms.evaluations.google_sign_in import (
	authorize_evaluator_calendar,
	authorize_google_calendar_access,
	google_calendar_callback,
)
from lms.lms.evaluations.jobs import (
	FAILED_INVITES_CACHE,
	mark_past_evals_awaiting_result,
	schedule_evals,
)
from lms.lms.evaluations.meetings import (
	add_participants,
	book_calendar_event,
	get_unscheduled_evaluations,
)
from lms.lms.evaluations.requests import (
	cancel_evaluation,
	get_evaluation_outcome,
	request_evaluation,
	schedule_meeting,
)
from lms.lms.evaluations.slots import group_slots_by_display_date
from lms.tests.test_helpers import BaseTestUtils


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

	def test_staff_book_as_a_learner_and_a_booking_needs_its_times(self):
		frappe.set_user(self.moderator)
		with self.assertRaisesRegex(frappe.PermissionError, "not enrolled"):
			self.book()
		frappe.set_user(self.learner)
		with self.assertRaisesRegex(frappe.ValidationError, "are required"):
			self.book(start_time="")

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

	def test_a_learner_is_offered_and_books_nothing_during_the_evaluators_time_off(self):
		days_off = [add_days(nowdate(), offset) for offset in range(5, 13)]
		monday = next(day for day in days_off if getdate(day).strftime("%A") == "Monday")
		frappe.set_user(self.learner)
		offered = {slot["date"] for day in get_schedule(self.course) for slot in day["slots"]}
		self.assertTrue(offered)
		self.assertFalse(offered & set(days_off))
		with self.assertRaisesRegex(frappe.ValidationError, "unavailable from"):
			self.book(date=monday, start_time="10:00:00", end_time="12:00:00")
		self.assertTrue(self.book())

	def test_a_learner_books_no_more_evaluations_than_allowed(self):
		frappe.db.set_value("LMS Course", self.course, "max_evaluations", 1)
		self.addCleanup(frappe.db.set_value, "LMS Course", self.course, "max_evaluations", 0)
		frappe.set_user(self.learner)
		cancelled = self.book()
		with patch("lms.lms.evaluations.meetings.cancel_google_event"):
			cancel_evaluation(cancelled)
		held = self.book()
		frappe.db.set_value(
			"LMS Certificate Request", held, {"status": "Completed", "date": add_days(nowdate(), -7)}
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Evaluations allowed: 1"):
			self.book(variant=1)

	def test_a_learner_books_only_the_courses_own_graders(self):
		self._create_enrollment(self.other_evaluator, self.course)
		frappe.set_user(self.other_evaluator)
		date, start_time, end_time = self._evaluator_slot(0)
		with self.assertRaisesRegex(frappe.ValidationError, "not an evaluator of this course"):
			frappe.get_doc(
				{
					"doctype": "LMS Certificate Request",
					"member": self.other_evaluator,
					"evaluator": self.other_evaluator,
					"course": self.course,
					"date": date,
					"start_time": start_time,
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
		with patch("lms.lms.evaluations.meetings.cancel_google_event") as cancel_google_event:
			cancel_evaluation(request)
		cancel_google_event.assert_called_once()
		stored = frappe.db.get_value("LMS Certificate Request", request, ["status", "event"], as_dict=True)
		self.assertEqual((stored.status, stored.event), ("Cancelled", None))
		self.assertFalse(frappe.db.exists("Event", event))
		self.assertTrue(frappe.db.exists("Event", live_class))
		with self.assertRaisesRegex(frappe.ValidationError, "Only an upcoming"):
			cancel_evaluation(request)

	def test_a_cancelled_booking_comes_back_only_as_a_new_one(self):
		frappe.set_user(self.learner)
		first = self.book()
		cancel_evaluation(first)
		frappe.set_user(self.other_learner)
		second = self.book()
		frappe.set_user(self.evaluator)
		with self.assertRaisesRegex(frappe.ValidationError, "already booked"):
			frappe.client.set_value("LMS Certificate Request", first, "status", "Upcoming")
		frappe.set_user(self.other_learner)
		cancel_evaluation(second)
		frappe.set_user(self.evaluator)
		frappe.client.set_value("LMS Certificate Request", first, "status", "Upcoming")
		self.assertEqual(frappe.db.get_value("LMS Certificate Request", first, "status"), "Upcoming")

	def test_no_mail_shows_a_learner_the_evaluators_address(self):
		frappe.set_user(self.learner)
		with patch.dict(frappe.conf, {"mail_login": "x@example.com"}), patch("frappe.sendmail") as sendmail:
			request = self.book()
		frappe.set_user("Administrator")
		learner, evaluator = (
			frappe.db.get_value("User", user, "email") for user in (self.learner, self.evaluator)
		)
		mail = sendmail.call_args.kwargs
		self.assertEqual((mail["recipients"], mail.get("cc"), mail["bcc"]), (learner, None, evaluator))

		reminder = frappe.get_doc("Notification", "Certificate Request Reminder")
		request = frappe.get_doc("LMS Certificate Request", request)
		context = get_context(request)
		reminder.load_standard_properties(context)
		recipients, cc, bcc = reminder.get_list_of_recipients(request, context)
		self.assertEqual((cc, bcc), ([], [evaluator]))
		self.assertNotIn(evaluator, recipients)

	def test_a_learner_books_twenty_times_an_hour_at_most(self):
		key = frappe.cache.make_key(f"rl:lms.lms.evaluations.requests.request_evaluation:{self.learner}:3600")
		frappe.cache.incrby(key, 20)
		self.addCleanup(frappe.cache.delete, key)
		frappe.set_user(self.learner)
		with patch("frappe.request", object()), self.assertRaises(frappe.RateLimitExceededError):
			self.book()

	def test_deleting_a_booking_drops_its_event(self):
		frappe.set_user(self.learner)
		request = self.book()
		frappe.set_user("Administrator")
		event = self.new_event("Evaluation")
		frappe.db.set_value("LMS Certificate Request", request, "event", event)
		with patch("lms.lms.evaluations.meetings.cancel_google_event") as cancel_google_event:
			frappe.delete_doc("LMS Certificate Request", request)
		cancel_google_event.assert_called_once()
		self.assertFalse(frappe.db.exists("Event", event))

	def test_staff_cannot_point_a_booking_at_another_event(self):
		"""Cancelling deletes the booking's event, so the field is the server's alone."""
		event = self.new_event("Private")
		frappe.set_user(self.learner)
		request = self.book()
		frappe.set_user(self.moderator)
		frappe.client.set_value("LMS Certificate Request", request, "event", event)
		self.assertFalse(frappe.db.get_value("LMS Certificate Request", request, "event"))

	def test_moving_a_booking_to_another_course_holds_the_booking_rules(self):
		other = self._create_course(title=f"Second Booking {frappe.generate_hash(length=6)}").name
		self._set_evaluator(other, self.other_evaluator)
		frappe.db.set_value("LMS Course", other, "evaluation", 1)
		self._create_enrollment(self.learner, other)
		frappe.set_user(self.learner)
		self.book()
		request = self.book(variant=1, course=other)
		frappe.set_user(self.moderator)
		with self.assertRaisesRegex(frappe.ValidationError, "already have an evaluation"):
			frappe.client.set_value("LMS Certificate Request", request, "course", self.course)

	def test_a_calendar_event_is_booked_without_contacts_and_never_for_a_cancelled_booking(self):
		frappe.set_user(self.learner)
		request = self.book()
		frappe.set_user("Administrator")
		emails = [frappe.db.get_value("User", user, "email") for user in (self.learner, self.evaluator)]
		frappe.db.delete("Contact", {"email_id": ("in", emails)})
		event = frappe.get_doc("Event", self.new_event("Evaluation"))
		add_participants(frappe._dict(member=self.learner, evaluator=self.evaluator), event)
		event.reload()
		self.assertCountEqual([guest.email for guest in event.event_participants], emails)

		frappe.db.set_value("LMS Certificate Request", request, "status", "Cancelled")
		with patch("lms.lms.evaluations.meetings.create_event") as create_event:
			book_calendar_event(request)
		create_event.assert_not_called()

	def test_an_old_booking_is_scheduled_once_its_evaluator_connects_a_calendar(self):
		request = self.book_as_learner(creation=add_days(nowdate(), -21))
		self.assertNotIn(request, get_unscheduled_evaluations())
		self.connect_calendar()
		self.assertIn(request, get_unscheduled_evaluations())

	def test_an_evaluation_that_has_started_is_not_scheduled(self):
		request = self.book_as_learner(date=nowdate(), start_time="00:00:00")
		self.connect_calendar()
		self.assertNotIn(request, get_unscheduled_evaluations())

	def test_a_failing_booking_is_tried_five_times_a_day(self):
		request = self.book_as_learner()
		self.connect_calendar()
		frappe.db.set_single_value("LMS Settings", "send_calendar_invite_for_evaluations", 1)
		self.addCleanup(frappe.cache.delete_value, f"{FAILED_INVITES_CACHE}:{request}")
		with patch(
			"lms.lms.evaluations.jobs.book_calendar_event", side_effect=ConnectionError
		) as book_calendar_event:
			for _ in range(6):
				schedule_evals()
		self.assertEqual(book_calendar_event.call_args_list.count(call(request)), 5)

	def test_a_booking_google_refuses_on_a_new_calendar_keeps_no_event(self):
		request = self.book_as_learner()
		self.connect_calendar()
		with (
			patch("lms.lms.evaluations.meetings.get_google_calendar_object") as create_calendar,
			patch("lms.lms.evaluations.meetings.update_meeting_details", side_effect=ConnectionError),
			self.assertRaises(ConnectionError),
		):
			book_calendar_event(request)
		create_calendar.assert_called_once_with("Booking Evaluator")
		self.assertFalse(frappe.db.get_value("LMS Certificate Request", request, "event"))

	def book_as_learner(self, **stored):
		frappe.set_user(self.learner)
		request = self.book()
		frappe.set_user("Administrator")
		if stored:
			frappe.db.set_value("LMS Certificate Request", request, stored, update_modified=False)
		return request

	def connect_calendar(self):
		frappe.new_doc(
			"Google Calendar",
			calendar_name="Booking Evaluator",
			user=self.evaluator,
			push_to_google_calendar=1,
			refresh_token="token",
		).db_insert()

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

		self._set_evaluator(self.course, self.other_evaluator)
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


class TestEvaluationScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.grader = cls._user("Grader", "LMS Evaluator")
		cls.other_grader = cls._user("Other Grader", "LMS Evaluator")
		cls.member = cls._user("Member")
		cls.instructor = cls._user("Instructor", "LMS Instructor")
		cls.course = cls._course_with_lessons(cls.instructor).name
		cls.other_course = cls._course_with_lessons(cls.instructor).name
		cls._set_evaluator(cls.course, cls.grader)
		cls._set_evaluator(cls.other_course, cls.other_grader)

	def evaluation(self, evaluator, **values):
		return {
			"doctype": "LMS Certificate Evaluation",
			"course": self.course,
			"member": self.member,
			"evaluator": evaluator,
			"date": nowdate(),
			"start_time": "10:00:00",
			"status": "Pending",
			**values,
		}

	def request(self, status="Upcoming", date=None):
		request = frappe.get_doc(
			{
				"doctype": "LMS Certificate Request",
				"course": self.course,
				"member": self.member,
				"evaluator": self.grader,
				"date": date or nowdate(),
				"start_time": "10:00:00",
				"end_time": "11:00:00",
				"status": status,
			}
		)
		request.flags.ignore_validate = True
		return request.insert().name

	def test_an_evaluator_reaches_only_the_evaluations_of_courses_they_grade(self):
		"""D2-5: any Batch Evaluator graded any learner on any course."""
		evaluation = frappe.get_doc(self.evaluation(self.grader)).insert().name
		frappe.set_user(self.other_grader)
		for attempt in (
			lambda: frappe.client.set_value("LMS Certificate Evaluation", evaluation, "summary", "x"),
			lambda: frappe.client.insert(self.evaluation(self.other_grader, start_time="12:00:00")),
			lambda: frappe.delete_doc("LMS Certificate Evaluation", evaluation),
		):
			with self.assertRaises(frappe.PermissionError):
				attempt()
		self.assertEqual(frappe.get_list("LMS Certificate Evaluation", {"name": evaluation}), [])

		frappe.set_user(self.grader)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("LMS Certificate Evaluation", evaluation, "course", self.other_course)
		frappe.client.set_value("LMS Certificate Evaluation", evaluation, {"status": "Pass", "rating": 0.8})

	def test_only_the_requests_evaluator_grades_an_open_request(self):
		request = self.request()
		frappe.set_user(self.other_grader)
		with self.assertRaises(frappe.PermissionError):
			grade_evaluation(request, "Pass", rating=4)
		frappe.set_user(self.grader)
		first = grade_evaluation(request, "Fail", rating=2)
		self.assertEqual(grade_evaluation(request, "Pass", rating=4), first)
		self.assertEqual(frappe.db.get_value("LMS Certificate Evaluation", first, "status"), "Pass")
		frappe.set_user("Administrator")
		cancelled = self.request("Cancelled", add_days(nowdate(), -1))
		frappe.set_user(self.grader)
		with self.assertRaisesRegex(frappe.ValidationError, "cancelled"):
			grade_evaluation(cancelled, "Pass", rating=4)

	def test_a_grade_reaches_only_those_who_may_read_the_evaluation(self):
		request = self.request()
		frappe.set_user(self.grader)
		grade_evaluation(request, "Fail", rating=2, summary="Not yet")
		self.assertEqual(get_evaluation_outcome(request)["evaluation"].summary, "Not yet")
		frappe.set_user(self.instructor)
		self.assertIsNone(get_evaluation_outcome(request)["evaluation"])

	def test_a_learner_picks_neither_the_evaluator_nor_the_status_of_a_request(self):
		self._create_enrollment(self.member, self.course)
		frappe.set_user(self.member)
		for values in ({"evaluator": self.other_grader}, {"status": "Completed"}):
			with self.subTest(values=values), self.assertRaises(frappe.PermissionError):
				frappe.client.insert(
					{
						"doctype": "LMS Certificate Request",
						"course": self.course,
						"member": self.member,
						"date": add_days(nowdate(), 20),
						"start_time": "10:00:00",
						"end_time": "11:00:00",
						**values,
					}
				)


class TestEvaluatorAvailability(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.evaluator = cls._user("Evaluator", "LMS Evaluator")
		cls.other = cls._user("Other Evaluator", "LMS Evaluator")
		cls.moderator = cls._user("Moderator", "Moderator")
		cls.student = cls._user("Student")

	def schedule(self, evaluator):
		return frappe.get_all("Evaluator Slot", {"parent": evaluator}, ["day", "start_time"], order_by="idx")

	def test_an_evaluator_writes_only_their_own_week_and_never_an_overlap(self):
		other_week = self.schedule(self.other)
		frappe.set_user(self.evaluator)
		with self.assertRaises(frappe.ValidationError):
			save_evaluator_availability(
				[
					{"day": "Friday", "start_time": "09:00", "end_time": "12:00"},
					{"day": "Friday", "start_time": "11:00", "end_time": "13:00"},
				]
			)
		save_evaluator_availability([{"day": "Monday", "start_time": "09:00", "end_time": "10:00"}])
		frappe.set_user("Administrator")
		self.assertEqual(len(self.schedule(self.evaluator)), 1)
		self.assertEqual(self.schedule(self.other), other_week)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			save_evaluator_availability([])

	def test_malformed_availability_is_refused_and_the_week_stays(self):
		slot = {"day": "Monday", "start_time": "09:00", "end_time": "10:00"}
		day_off = add_days(nowdate(), 3)
		refused = {
			"a time that is no time": {"schedule": [{**slot, "start_time": "not a time"}]},
			"no end time": {"schedule": [{**slot, "end_time": None}]},
			"a day that is no day": {"schedule": [{**slot, "day": "Someday"}]},
			"a date that is no date": {
				"schedule": [slot],
				"unavailable_from": "soon",
				"unavailable_to": day_off,
			},
			"half a time off": {"schedule": [slot], "unavailable_from": day_off},
			"time off that ends before it starts": {
				"schedule": [slot],
				"unavailable_from": day_off,
				"unavailable_to": nowdate(),
			},
		}
		frappe.set_user(self.evaluator)
		week = self.schedule(self.evaluator)
		for case, values in refused.items():
			with self.subTest(case=case), self.assertRaises(frappe.ValidationError):
				save_evaluator_availability(**values)
		self.assertEqual(self.schedule(self.evaluator), week)
		saved = save_evaluator_availability([slot], day_off, day_off)
		self.assertEqual(str(saved["slots"]["unavailable_to"]), day_off)

	def test_a_half_time_off_or_a_junk_slot_time_is_refused_on_every_door(self):
		doc = frappe.get_doc("Evaluator Schedule", self.evaluator)
		doc.unavailable_from, doc.unavailable_to = add_days(nowdate(), 3), None
		with self.assertRaisesRegex(frappe.ValidationError, "both dates"):
			doc.validate()
		doc.unavailable_from = None
		doc.append("schedule", {"day": "Monday", "start_time": "abc", "end_time": "10:00"})
		with self.assertRaisesRegex(frappe.ValidationError, "not a valid time"):
			doc.validate()

	def test_reading_availability_creates_nothing_and_grants_nothing(self):
		learner = self._user("Not An Evaluator")
		frappe.set_user(self.moderator)
		with self.assertRaises(frappe.PermissionError):
			get_evaluator_details(learner)
		self.assertFalse(frappe.db.exists("Evaluator Schedule", learner))
		self.assertNotIn("LMS Evaluator", frappe.get_roles(learner))

	def test_evaluators_cannot_make_or_change_evaluator_records(self):
		frappe.set_user(self.evaluator)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert({"doctype": "Evaluator Schedule", "evaluator": self.student})
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("Evaluator Schedule", self.other, "unavailable_from", nowdate())


class TestEvaluatorCalendarSignIn(BaseTestUtils):
	"""D2-10: Google's callback must finish only the sign-in the caller started."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.evaluator = cls._user("Calendar Evaluator", "LMS Evaluator")
		settings = frappe.get_doc("Google Settings")
		settings.update({"enable": 1, "client_id": "test-client-id", "client_secret": "test-client-secret"})
		settings.save()

	def setUp(self):
		super().setUp()
		frappe.cache.delete_value(f"{EVALUATOR_CALENDAR_CACHE}:{self.evaluator}")
		frappe.local.response = frappe._dict()
		self.addCleanup(setattr, frappe.local.flags, "commit", False)
		uri = patch(
			"lms.lms.evaluations.google_sign_in.google_callback_uri", return_value="https://lms.test/callback"
		)
		uri.start()
		self.addCleanup(uri.stop)

	def token(self, body):
		return patch("requests.post", return_value=MagicMock(**{"json.return_value": body}))

	def test_a_code_from_another_sign_in_is_refused_and_the_real_one_finishes(self):
		frappe.set_user(self.evaluator)
		authorize_evaluator_calendar()
		pending = frappe.cache.get_value(f"{EVALUATOR_CALENDAR_CACHE}:{self.evaluator}")
		for state in (None, "forged-state"):
			with self.token({"refresh_token": "attackers"}) as token_request:
				with self.assertRaises(frappe.PermissionError):
					google_calendar_callback(code="attackers-code", state=state)
			token_request.assert_not_called()
		frappe.cache.set_value(f"{FAILED_INVITES_CACHE}:request", 5, expires_in_sec=60)
		with self.token({"refresh_token": "fresh"}):
			google_calendar_callback(code="code", state=pending["state"])
		self.assertIsNone(frappe.cache.get_value(f"{FAILED_INVITES_CACHE}:request"))
		calendar = frappe.get_doc("Google Calendar", {"user": self.evaluator})
		self.assertEqual(calendar.get_password("refresh_token"), "fresh")
		# Desk's Authorize comes back to the same callback.
		frappe.set_user("Administrator")
		url = authorize_google_calendar_access(calendar.name, reauthorize=True)["url"]
		self.assertIn("redirect_uri=https://lms.test/callback&", url)

	def test_sign_in_asks_google_for_the_account_chooser(self):
		frappe.set_user(self.evaluator)
		base_url = "https://accounts.google.com/o/oauth2/v2/auth?access_type=offline&prompt=none&client_id=x"
		with patch(
			"frappe.integrations.doctype.google_calendar.google_calendar.get_authentication_url",
			return_value={"url": base_url},
		):
			url = authorize_evaluator_calendar()["url"]
		params = parse_qs(urlsplit(url).query, keep_blank_values=True)
		pending = frappe.cache.get_value(f"{EVALUATOR_CALENDAR_CACHE}:{self.evaluator}")
		self.assertEqual(params["prompt"], ["select_account consent"])
		self.assertEqual(params["state"], [pending["state"]])
		self.assertEqual(params["access_type"], ["offline"])

	def test_staff_cannot_make_a_calendar_for_an_evaluator(self):
		frappe.set_user(self._user("Calendar Instructor", "LMS Instructor"))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{"doctype": "Google Calendar", "calendar_name": "Planted", "user": self.evaluator}
			).insert()


@patch("lms.lms.schedule_utils.get_system_timezone", return_value="Asia/Kolkata")
class TestSlotGrouping(UnitTestCase):
	def _slot(self, date, start, end, day):
		return frappe._dict(
			{
				"day": day,
				"date": getdate(date),
				"start_time": to_timedelta(start),
				"end_time": to_timedelta(end),
			}
		)

	def test_monday_slots_land_on_sunday_for_us_west(self, _system_timezone):
		groups = group_slots_by_display_date(
			[self._slot("2026-08-03", "09:00:00", "10:00:00", "Monday")], "America/Los_Angeles"
		)
		self.assertEqual(groups[0]["display_date"], "2026-08-02")
		self.assertEqual(groups[0]["display_day"], "Sunday")
		self.assertEqual(groups[0]["display_timezone_label"], "America/Los_Angeles (GMT-7:00)")

		slot = groups[0]["slots"][0]
		self.assertEqual(slot["display_start_time"], "20:30:00")
		# Untouched: this is what the booking submits.
		self.assertEqual(slot["date"], "2026-08-03")
		self.assertEqual(slot["day"], "Monday")

	def test_end_carries_its_own_display_date_when_it_crosses_midnight(self, _system_timezone):
		groups = group_slots_by_display_date(
			[self._slot("2026-08-03", "17:00:00", "19:00:00", "Monday")], "Pacific/Auckland"
		)
		self.assertEqual(groups[0]["display_date"], "2026-08-03")

		slot = groups[0]["slots"][0]
		self.assertEqual(slot["display_start_time"], "23:30:00")
		self.assertEqual(slot["display_end_time"], "01:30:00")
		self.assertEqual(slot["display_end_date"], "2026-08-04")
