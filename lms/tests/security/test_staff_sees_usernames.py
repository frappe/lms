# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import json
import re

import frappe

from lms.lms.access.assessment import get_assessment_authors
from lms.lms.dashboard.course import get_course_student_detail, get_course_students
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission as get_assignment_submission,
)
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import grade_submission
from lms.lms.doctype.lms_certificate_request.lms_certificate_request import get_evaluation_outcome
from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
	get_submission as get_exercise_submission,
)
from lms.lms.test_helpers import BaseTestUtils

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


class TestStaffSeesUsernames(BaseTestUtils):
	"""A non-Moderator staff member gets a learner's username, full name and image, never
	their user ID, which is the email on sites older than Frappe v17. Their actions still work."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user(
			f"ssu-instr-{suffix}@example.com", "Ivy", "Instr", ["LMS Instructor", "LMS Evaluator"]
		)
		cls.co_author = cls._create_user(f"ssu-co-{suffix}@example.com", "Cora", "Co", ["LMS Instructor"])
		cls.learner = cls._create_user(f"ssu-learner-{suffix}@example.com", "Lea", "Learner", ["LMS Student"])
		cls.course = cls._create_course(f"Usernames {suffix}", instructor=cls.instructor.name).name

		cls.assignment = cls._create_assignment(f"Usernames Assignment {suffix}")
		cls.programming_exercise = cls._create_programming_exercise(f"Usernames Exercise {suffix}")
		for doctype, name in (
			("LMS Assignment", cls.assignment.name),
			("LMS Programming Exercise", cls.programming_exercise.name),
		):
			cls._place_in_lesson(cls.course, doctype, name)
		cls._set_authors("LMS Assignment", cls.assignment.name, [cls.instructor.name, cls.co_author.name])

		cls._create_enrollment(cls.learner.name, cls.course)
		cls.enrollment = frappe.db.get_value(
			"LMS Enrollment", {"member": cls.learner.name, "course": cls.course}
		)
		cls.assignment_submission = cls._create_assignment_submission(cls.learner.name).name
		cls.exercise_submission = cls._create_programming_exercise_submission(cls.learner.name).name
		cls.request = cls._insert_raw(
			"LMS Certificate Request",
			member=cls.learner.name,
			course=cls.course,
			evaluator=cls.instructor.name,
			date=frappe.utils.add_days(frappe.utils.nowdate(), 1),
			start_time="10:00:00",
			end_time="11:00:00",
			status="Upcoming",
		)

	@classmethod
	def _insert_raw(cls, doctype, **fields):
		"""Written straight to the table: booking calls out to calendars and checks slots."""
		doc = frappe.get_doc({"doctype": doctype, **fields})
		doc.name = frappe.generate_hash(length=10)
		doc.db_insert()
		return doc.name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def as_instructor(self, fn):
		frappe.set_user(self.instructor.name)
		try:
			return fn()
		finally:
			frappe.set_user("Administrator")

	def endpoints(self):
		return {
			"get_course_students": lambda: get_course_students(self.course),
			"get_course_student_detail": lambda: get_course_student_detail(self.course, self.enrollment),
			"get_assignment_submission": lambda: get_assignment_submission(self.assignment_submission),
			"get_exercise_submission": lambda: get_exercise_submission(self.exercise_submission),
			"get_assessment_authors": lambda: get_assessment_authors("LMS Assignment", self.assignment.name),
			"get_evaluation_outcome": lambda: get_evaluation_outcome(self.request),
		}

	def test_no_response_holds_an_email_shaped_user_id(self):
		for name, fn in self.endpoints().items():
			with self.subTest(endpoint=name):
				payload = json.dumps(self.as_instructor(fn), default=str)
				self.assertEqual(EMAIL.findall(payload), [])

	def test_submissions_name_the_learner_by_username(self):
		for fn in (
			lambda: get_assignment_submission(self.assignment_submission),
			lambda: get_exercise_submission(self.exercise_submission),
		):
			self.assertEqual(self.as_instructor(fn)["username"], self.learner.username)

	def test_authors_are_named_by_username(self):
		authors = self.as_instructor(lambda: get_assessment_authors("LMS Assignment", self.assignment.name))
		self.assertEqual(
			[author["username"] for author in authors["authors"]],
			[self.instructor.username, self.co_author.username],
		)

	def test_the_reviewer_still_grades_the_submission_they_read(self):
		submission = self.as_instructor(lambda: get_assignment_submission(self.assignment_submission))
		self.as_instructor(lambda: grade_submission(submission["name"], "Fail", "Try again"))
		self.assertEqual(
			frappe.db.get_value("LMS Assignment Submission", self.assignment_submission, "status"), "Fail"
		)

	def test_the_evaluation_outcome_is_found_from_the_request(self):
		self._insert_raw(
			"LMS Certificate Evaluation",
			member=self.learner.name,
			course=self.course,
			evaluator=self.instructor.name,
			date=frappe.utils.nowdate(),
			start_time="10:00:00",
			end_time="11:00:00",
			status="Pass",
			rating=0.8,
		)
		outcome = self.as_instructor(lambda: get_evaluation_outcome(self.request))
		self.assertEqual((outcome["evaluation"]["status"], outcome["certificate"]), ("Pass", None))

	def test_a_learner_cannot_read_another_requests_outcome(self):
		other = self._create_user(
			f"ssu-other-{frappe.generate_hash(length=6)}@example.com", "Ola", "Other", ["LMS Student"]
		)
		frappe.set_user(other.name)
		with self.assertRaises(frappe.PermissionError):
			get_evaluation_outcome(self.request)
