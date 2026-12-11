from unittest.mock import patch

import frappe
import frappe.client
import requests
from frappe.utils import add_days, now_datetime

from lms.lms.doctype.lms_assignment.lms_assignment import get_assignment
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	grade_submission,
	save_own_submission,
)
from lms.lms.doctype.lms_programming_exercise.lms_programming_exercise import delete_programming_exercise
from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
	get_exercise,
	submit_exercise,
)
from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils

RUNNER = (
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.run_test_cases"
)


class AssessmentTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.evaluator = cls._user("Evaluator", Role.EVALUATOR)
		cls.other_instructor = cls._user("Other Instructor", Role.INSTRUCTOR)
		cls.student = cls._user("Student")
		cls.outsider = cls._user("Outsider")
		cls.course = cls._course_with_lessons(cls.instructor).name
		cls._set_evaluator(cls.course, cls.evaluator)
		cls._create_enrollment(cls.student, cls.course)


class TestAssignmentSubmission(AssessmentTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.assignment = cls._create_assignment(f"Essay {frappe.generate_hash(length=6)}").name
		frappe.db.set_value("LMS Assignment", cls.assignment, "answer", "The model answer.")
		cls._place_in_lesson(cls.course, "LMS Assignment", cls.assignment)

	def submit(self, user, answer="My answer."):
		frappe.set_user(user)
		name = save_own_submission(self.assignment, answer)
		frappe.set_user("Administrator")
		return name

	def test_only_a_learner_the_assignment_reaches_submits(self):
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			save_own_submission(self.assignment, "x")
		name = self.submit(self.student)
		stored = frappe.db.get_value("LMS Assignment Submission", name, ["member", "course", "status"])
		self.assertEqual(stored, (self.student, self.course, "Not Graded"))

	def test_an_empty_answer_is_not_a_submission(self):
		for answer in (None, "", "<p></p>"):
			with self.subTest(answer=answer), self.assertRaisesRegex(frappe.ValidationError, "Add an answer"):
				self.submit(self.student, answer)

	def test_a_learner_sets_no_grade_course_or_batch(self):
		"""C-10: the course and batch come from the placement, the grade from a grader."""
		other_course = self._course_with_lessons(self.other_instructor).name
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(
				{
					"doctype": "LMS Assignment Submission",
					"assignment": self.assignment,
					"answer": "a",
					"status": "Pass",
					"course": other_course,
				}
			)
		name = self.submit(self.student)
		frappe.set_user(self.student)
		for field, value in (("status", "Pass"), ("course", other_course)):
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				frappe.client.set_value("LMS Assignment Submission", name, field, value)

	def test_only_an_evaluator_grades_and_never_their_own_answer(self):
		"""C-3: any Course Creator or Batch Evaluator filed graded submissions, for themselves too."""
		name = self.submit(self.student)
		for user in (self.instructor, self.other_instructor, self.student):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				grade_submission(name, "Pass")
		frappe.set_user(self.evaluator)
		grade_submission(name, "Pass", "Good.")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "status"), "Pass")

		frappe.set_user("Administrator")
		self._create_enrollment(self.evaluator, self.course)
		own = self.submit(self.evaluator)
		frappe.set_user(self.evaluator)
		with self.assertRaises(frappe.PermissionError):
			grade_submission(own, "Pass")

	def test_a_graded_answer_cannot_change(self):
		"""C-7."""
		name = self.submit(self.student)
		frappe.set_user(self.evaluator)
		grade_submission(name, "Fail")
		with self.assertRaisesRegex(frappe.ValidationError, "graded"):
			self.submit(self.student, "A better answer.")

	def test_a_learner_never_reads_the_model_answer(self):
		frappe.set_user(self.student)
		self.assertIsNone(get_assignment(self.assignment).get("answer"))
		self.assertFalse(frappe.has_permission("LMS Assignment", "read", self.assignment))
		frappe.set_user(self.evaluator)
		self.assertTrue(frappe.has_permission("LMS Assignment", "read", self.assignment))

	def test_markup_in_answers_and_comments_is_cleaned(self):
		phishing = '<form action="https://evil.example"><input name="password"></form><b>ok</b>'
		name = self.submit(self.student, phishing)
		frappe.set_user(self.evaluator)
		grade_submission(name, "Pass", phishing + "<script>x()</script>")
		stored = frappe.db.get_value("LMS Assignment Submission", name, ["answer", "comments"])
		for value in stored:
			self.assertIn("<b>ok</b>", value)
			for tag in ("<form", "<input", "<script"):
				self.assertNotIn(tag, value)

	def test_a_closed_assignment_takes_no_answer(self):
		frappe.db.set_value(
			"LMS Assignment",
			self.assignment,
			{
				"enable_scheduling": 1,
				"schedule_start": add_days(now_datetime(), -2),
				"schedule_end": add_days(now_datetime(), -1),
			},
		)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.ValidationError):
			save_own_submission(self.assignment, "Late.")

	def test_an_audio_assignment_takes_only_audio(self):
		audio = (
			frappe.get_doc(
				{"doctype": "LMS Assignment", "title": "Pitch", "question": "Record it.", "type": "Audio"}
			)
			.insert()
			.name
		)
		self._place_in_lesson(self.course, "LMS Assignment", audio)
		frappe.set_user(self.student)
		for answer in ({"assignment_attachment": "/files/notes.pdf"}, {"answer": "Only text."}):
			with self.subTest(answer=answer), self.assertRaises(frappe.ValidationError):
				save_own_submission(audio, **answer)
		name = save_own_submission(audio, assignment_attachment="/files/pitch.m4a")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "type"), "Audio")


class TestProgrammingExercise(AssessmentTestCase):
	def setUp(self):
		super().setUp()
		self.exercise = (
			frappe.get_doc(
				{
					"doctype": "LMS Programming Exercise",
					"title": f"Sum {frappe.generate_hash(length=6)}",
					"language": "Python",
					"problem_statement": "<p>Add two integers.</p>",
					"test_cases": [
						{"input": "2 3", "expected_output": "5", "hidden": 0},
						{"input": "0 0", "expected_output": "0", "hidden": 1},
					],
				}
			)
			.insert()
			.name
		)
		self._set_authors("LMS Programming Exercise", self.exercise, [self.instructor])
		self._place_in_lesson(self.course, "LMS Programming Exercise", self.exercise)

	def run_as(self, user, outputs, code="print(sum(inputs))"):
		frappe.set_user(user)
		with patch(RUNNER, return_value=outputs) as runner:
			name = submit_exercise(self.exercise, code)
		frappe.set_user("Administrator")
		return frappe.get_doc("LMS Programming Exercise Submission", name), runner

	def test_a_learner_never_receives_a_hidden_expected_output(self):
		enrolled_staff = self._user("Enrolled Creator", Role.INSTRUCTOR)
		self._create_enrollment(enrolled_staff, self.course)
		for user in (self.student, enrolled_staff):
			frappe.set_user(user)
			with self.subTest(user=user):
				visible, hidden = get_exercise(self.exercise)["test_cases"]
				self.assertEqual((visible["expected_output"], hidden["expected_output"]), ("5", None))
		frappe.set_user(self.instructor)
		self.assertEqual(get_exercise(self.exercise)["test_cases"][1]["expected_output"], "0")

	def test_the_verdict_comes_from_the_code_the_server_ran(self):
		submission, runner = self.run_as(self.student, ["5", "1"], code="print(1)")
		self.assertEqual(runner.call_args.args[1], "print(1)")
		self.assertEqual(submission.status, "Failed")
		self.assertEqual([row.status for row in submission.test_cases], ["Passed", "Failed"])
		self.assertIsNone(submission.test_cases[1].expected_output)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value(
				"LMS Programming Exercise Submission", submission.name, "status", "Passed"
			)

	def test_an_unreachable_runner_saves_nothing(self):
		frappe.set_user(self.student)
		with patch("lms.lms.code_runner.requests.post", side_effect=requests.ConnectionError):
			with self.assertRaises(frappe.ValidationError):
				submit_exercise(self.exercise, "print(1)")
		self.assertFalse(frappe.db.exists("LMS Programming Exercise Submission", {"exercise": self.exercise}))

	def test_only_an_author_or_moderator_deletes_an_exercise_with_its_submissions(self):
		self.run_as(self.student, ["5", "0"])
		# A placed exercise cannot be deleted; the placement is not what this tests.
		frappe.db.delete("LMS Lesson Assessment", {"assessment_name": self.exercise})
		for user in (self.other_instructor, self.evaluator):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				delete_programming_exercise(self.exercise)
		frappe.set_user(self.instructor)
		delete_programming_exercise(self.exercise)
		self.assertFalse(frappe.db.exists("LMS Programming Exercise Submission", {"exercise": self.exercise}))
		self.assertFalse(frappe.db.exists("LMS Programming Exercise", self.exercise))
