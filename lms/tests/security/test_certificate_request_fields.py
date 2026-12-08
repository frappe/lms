# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, getdate

from lms.lms.doctype.lms_certificate_request.lms_certificate_request import request_evaluation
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
		instructor = cls._create_user(
			f"crf-instr-{hash}@example.com", "Ivy", "Instr", ["Course Creator"]
		).name
		cls.course = cls._create_course(f"Certificate Fields {hash}", instructor=instructor).name
		frappe.db.set_value(
			"LMS Course", cls.course, {"evaluator": cls.evaluator, "enable_certification": 1, "evaluation": 1}
		)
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

	def _book(self, day_offset, course=None):
		"""Book as the learner does, through request_evaluation."""
		date = add_days(getdate(), day_offset)
		name = request_evaluation(
			course or self.course, str(date), "10:00:00", "10:30:00", date.strftime("%A")
		)
		return frappe.get_doc("LMS Certificate Request", name)

	def test_a_learner_gets_the_courses_evaluator(self):
		frappe.set_user(self.student)
		doc = self._book(1)
		self.assertEqual(doc.evaluator, self.evaluator)
		self.assertEqual(doc.evaluator_name, "Eve Eval")
		self.assertEqual(doc.status, "Upcoming")
		self.assertFalse(doc.google_meet_link)

	def test_a_learner_books_only_for_a_course_they_are_enrolled_in(self):
		other_course = self._create_course(f"Certificate Fields Other {self.hash}", instructor=self.moderator)
		frappe.db.set_value(
			"LMS Course",
			other_course.name,
			{"evaluator": self.evaluator, "enable_certification": 1, "evaluation": 1},
		)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			self._book(4, course=other_course.name)
		# Staff still book a slot on a learner's behalf.
		frappe.set_user(self.moderator)
		doc = self._request(4, course=other_course.name, member=self.student).insert()
		self.assertEqual(doc.course, other_course.name)

	def test_a_learner_cannot_pick_the_evaluator_link_or_status(self):
		"""request_evaluation takes none of them, and a learner's REST insert is refused."""
		frappe.set_user(self.student)
		request = self._request(
			2,
			evaluator=self.other_evaluator,
			google_meet_link="https://example.com/not-the-meeting",
			status="Completed",
		)
		with self.assertRaises(frappe.PermissionError):
			request.insert()

	def test_a_learner_cannot_change_them_on_a_saved_request(self):
		frappe.set_user(self.student)
		doc = self._book(4)
		frappe.db.set_value(
			"LMS Certificate Request", doc.name, "google_meet_link", "https://meet.example.com/real"
		)
		doc.reload()
		doc.google_meet_link = "https://example.com/planted"
		doc.status = "Completed"
		doc.evaluator = self.other_evaluator
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		stored = frappe.db.get_value(
			"LMS Certificate Request", doc.name, ["google_meet_link", "status", "evaluator"], as_dict=True
		)
		self.assertEqual(
			(stored.google_meet_link, stored.status, stored.evaluator),
			("https://meet.example.com/real", "Upcoming", self.evaluator),
		)

	def test_a_saved_request_keeps_the_evaluator_it_was_given(self):
		"""Staff may book a learner with another evaluator; a later change to the
		course's default does not reassign it."""
		frappe.set_user(self.moderator)
		doc = self._request(
			3, start_time="12:00:00", end_time="12:30:00", member=self.student, evaluator=self.other_evaluator
		).insert()
		frappe.db.set_value("LMS Course", self.course, "evaluator", self.other_evaluator)
		self.addCleanup(frappe.db.set_value, "LMS Course", self.course, "evaluator", self.evaluator)
		doc.reload()
		doc.date = add_days(getdate(), 4)
		doc.save()
		self.assertEqual(doc.evaluator, self.other_evaluator)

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
