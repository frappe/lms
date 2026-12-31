# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, getdate

from lms.lms.doctype.course_evaluator.course_evaluator import get_schedule
from lms.lms.test_helpers import BaseTestUtils


class TestCertificateRequestFields(BaseTestUtils):
	"""A learner books a slot; the server decides who evaluates it, what the meeting
	link is and what state it is in. Only staff may set those themselves."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.hash = hash
		cls.student = cls._create_user(f"crf-stud-{hash}@example.com", "Sam", "Stud", ["LMS Student"]).name
		cls.moderator = cls._create_user(f"crf-mod-{hash}@example.com", "Mo", "Derator", ["Moderator"]).name
		cls.evaluator = cls._create_user(
			f"crf-eval-{hash}@example.com", "Eve", "Eval", ["Batch Evaluator"]
		).name
		cls.other_evaluator = cls._create_user(
			f"crf-other-{hash}@example.com", "Oona", "Eval", ["Batch Evaluator"]
		).name
		cls._create_evaluator(cls.evaluator)
		cls._create_evaluator(cls.other_evaluator)
		cls._offer_slots(cls.evaluator, ("10:00:00", "10:30:00"))
		instructor = cls._create_user(
			f"crf-instr-{hash}@example.com", "Ivy", "Instr", ["Course Creator"]
		).name
		cls.course = cls._create_course(f"Certificate Fields {hash}", instructor=instructor).name
		frappe.db.set_value("LMS Course", cls.course, "evaluator", cls.evaluator)
		cls._create_enrollment(cls.student, cls.course)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _request(self, day_offset, **fields):
		doc = frappe.new_doc("LMS Certificate Request")
		doc.update(
			{
				"course": self.course,
				# Before the evaluators' unavailable window (today + 5..12). A distinct
				# day per test keeps validate_slot out of the way.
				"date": add_days(getdate(), day_offset),
				"start_time": "10:00:00",
				"end_time": "10:30:00",
				**fields,
			}
		)
		return doc

	def test_a_learner_gets_the_courses_evaluator(self):
		frappe.set_user(self.student)
		doc = self._request(1).insert()
		self.assertEqual(doc.evaluator, self.evaluator)
		self.assertEqual(doc.evaluator_name, "Eve Eval")
		self.assertEqual(doc.status, "Upcoming")
		self.assertFalse(doc.google_meet_link)

	def test_a_learner_books_only_for_a_course_they_are_enrolled_in(self):
		other_course = self._create_course(f"Certificate Fields Other {self.hash}", instructor=self.moderator)
		frappe.db.set_value("LMS Course", other_course.name, "evaluator", self.evaluator)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			self._request(4, course=other_course.name).insert()
		# Staff still book a slot on a learner's behalf.
		frappe.set_user(self.moderator)
		doc = self._request(4, course=other_course.name, member=self.student).insert()
		self.assertEqual(doc.course, other_course.name)

	def test_a_learner_cannot_pick_the_evaluator(self):
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			self._request(2, evaluator=self.other_evaluator).insert()
		# Naming the assigned one is harmless.
		doc = self._request(2, evaluator=self.evaluator).insert()
		self.assertEqual(doc.evaluator, self.evaluator)

	def test_a_learners_link_and_status_are_dropped(self):
		frappe.set_user(self.student)
		doc = self._request(
			3, google_meet_link="https://example.com/not-the-meeting", status="Completed"
		).insert()
		self.assertFalse(doc.google_meet_link)
		self.assertEqual(doc.status, "Upcoming")
		self.assertEqual(frappe.db.get_value("LMS Certificate Request", doc.name, "status"), "Upcoming")

	def test_a_learner_cannot_change_them_on_a_saved_request(self):
		frappe.set_user(self.student)
		doc = self._request(4).insert()
		frappe.db.set_value(
			"LMS Certificate Request", doc.name, "google_meet_link", "https://meet.example.com/real"
		)
		doc.reload()
		doc.google_meet_link = "https://example.com/planted"
		doc.status = "Completed"
		doc.save(ignore_permissions=True)
		self.assertEqual(doc.google_meet_link, "https://meet.example.com/real")
		self.assertEqual(doc.status, "Upcoming")

	def test_a_learner_keeps_the_evaluator_a_saved_request_was_given(self):
		"""Staff may book a learner with another evaluator, and the course's default
		may change later; neither may block the learner's own save."""
		frappe.set_user(self.moderator)
		doc = self._request(
			3, start_time="12:00:00", end_time="12:30:00", member=self.student, evaluator=self.other_evaluator
		).insert()
		frappe.set_user(self.student)
		doc.reload()
		doc.date = add_days(getdate(), 4)
		doc.save(ignore_permissions=True)
		self.assertEqual(doc.evaluator, self.other_evaluator)

		frappe.db.set_value("LMS Course", self.course, "evaluator", self.other_evaluator)
		self.addCleanup(frappe.db.set_value, "LMS Course", self.course, "evaluator", self.evaluator)
		doc.reload()
		doc.date = add_days(getdate(), 3)
		doc.save(ignore_permissions=True)
		self.assertEqual(doc.evaluator, self.other_evaluator)
		# Changing it is still refused.
		doc.evaluator = self.evaluator
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)

	def test_a_learner_buys_a_paid_certificate_before_booking_its_evaluation(self):
		frappe.db.set_value("LMS Course", self.course, "paid_certificate", 1)
		batch = self._create_batch(
			self.course, instructor=self.moderator, title=f"Paid {self.hash}", evaluator=self.evaluator
		)
		frappe.set_user(self.student)
		with self.assertRaisesRegex(frappe.PermissionError, "Buy the certificate"):
			self._request(1).insert()
		# A batch the learner is not in does not stand in for the purchase.
		with self.assertRaisesRegex(frappe.PermissionError, "through this batch"):
			self._request(1, batch_name=batch.name).insert()

		enrollment = {"member": self.student, "course": self.course}
		frappe.db.set_value("LMS Enrollment", enrollment, "purchased_certificate", 1)
		self.assertEqual(self._request(1).insert().status, "Upcoming")

	def test_a_learner_books_only_a_slot_the_evaluator_offers(self):
		frappe.set_user(self.student)
		for start_time, end_time in (
			("10:00:00", "12:00:00"),
			("13:00:00", "13:30:00"),
			("10:30:00", "10:00:00"),
			("10:00:00", "-01:00:00"),
		):
			with self.subTest(start_time=start_time, end_time=end_time):
				with self.assertRaises(frappe.ValidationError):
					self._request(1, start_time=start_time, end_time=end_time).insert()

	def test_the_stored_times_are_within_one_day(self):
		"""mark_eval_as_completed reads them back for every booking in one run."""
		frappe.set_user(self.student)
		doc = self._request(1, end_time="34:30:00").insert()
		self.assertEqual(str(frappe.db.get_value(doc.doctype, doc.name, "end_time")), "10:30:00")

	def test_an_evaluation_ends_after_it_starts_for_staff_too(self):
		frappe.set_user(self.moderator)
		with self.assertRaisesRegex(frappe.ValidationError, "must end after it starts"):
			self._request(1, member=self.student, end_time="09:00:00").insert()

	def test_two_bookings_of_an_evaluator_do_not_overlap(self):
		frappe.set_user(self.moderator)
		self._request(1, member=self.student).insert()
		for start_time, end_time in (("10:15:00", "10:45:00"), ("09:30:00", "11:00:00")):
			with (
				self.subTest(start_time=start_time),
				self.assertRaisesRegex(frappe.ValidationError, "already booked"),
			):
				self._request(1, member=self.moderator, start_time=start_time, end_time=end_time).insert()
		# The next one may start when the first ends.
		self._request(1, member=self.moderator, start_time="10:30:00", end_time="11:00:00").insert()

	def test_a_slot_that_a_booking_overlaps_is_not_offered(self):
		def offered(day):
			frappe.set_user(self.student)
			return [
				slot
				for row in get_schedule(self.course)
				for slot in row.get("slots")
				if getdate(slot.get("date")) == day
			]

		day = add_days(getdate(), 1)
		self.assertTrue(offered(day))
		frappe.set_user(self.moderator)
		self._request(1, member=self.moderator, start_time="10:15:00", end_time="10:45:00").insert()
		self.assertFalse(offered(day))

	def test_a_booking_without_a_time_names_the_missing_field(self):
		frappe.set_user(self.moderator)
		name = self._request(1, member=self.student).insert().name
		for field in ("date", "start_time", "end_time"):
			with self.subTest(field=field), self.assertRaises(frappe.MandatoryError):
				request = frappe.get_doc("LMS Certificate Request", name)
				request.set(field, None)
				request.save()

	def test_staff_still_set_them(self):
		frappe.set_user(self.moderator)
		doc = self._request(
			4,
			start_time="11:00:00",
			end_time="11:30:00",
			member=self.student,
			evaluator=self.other_evaluator,
			google_meet_link="https://meet.example.com/staff",
			status="Completed",
		).insert()
		self.assertEqual(doc.evaluator, self.other_evaluator)
		self.assertEqual(doc.evaluator_name, "Oona Eval")
		self.assertEqual(doc.google_meet_link, "https://meet.example.com/staff")
		self.assertEqual(doc.status, "Completed")
