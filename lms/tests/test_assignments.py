from unittest.mock import patch

import frappe
import frappe.client
import requests
from frappe.utils import add_days, now_datetime

from lms.lms.access.assessment import get_deletable_assessments
from lms.lms.batches.assessments import add_batch_assessments
from lms.lms.doctype.lms_assignment.lms_assignment import get_assignment
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission as get_assignment_submission,
)
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	grade_submission,
	save_own_submission,
)
from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
	get_exercise,
	get_own_submissions,
	get_submission,
	score_outputs,
	submit_exercise,
)
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils

PAUSED = "lms.lms.code_runner.RUNS_PAUSED"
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

	def test_only_an_evaluator_grades_others(self):
		"""C-3: any Course Creator or Batch Evaluator filed graded submissions, for themselves too."""
		name = self.submit(self.student)
		for user in (self.instructor, self.other_instructor, self.student):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				grade_submission(name, "Pass")
			# A call that changes nothing is refused too.
			with self.subTest(user=user, unchanged=True), self.assertRaises(frappe.PermissionError):
				grade_submission(name, "Not Graded")
		frappe.set_user(self.evaluator)
		grade_submission(name, "Pass", "Good.")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "status"), "Pass")

	def test_staff_of_the_course_grade_their_own(self):
		moderator = self._user("Moderator", Role.MODERATOR)
		for user in (self.instructor, self.evaluator, moderator, "Administrator"):
			own = self.submit(user)
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertTrue(get_assignment_submission(own)["can_grade_own"])
				grade_submission(own, "Pass")
				self.assertEqual(frappe.db.get_value("LMS Assignment Submission", own, "status"), "Pass")
			frappe.set_user("Administrator")

	def test_an_evaluator_without_the_role_does_not_grade_their_own(self):
		own = self.submit(self.evaluator)
		frappe.get_doc("User", self.evaluator).remove_roles(Role.EVALUATOR)
		frappe.set_user(self.evaluator)
		with self.assertRaisesRegex(frappe.PermissionError, "your own submission"):
			grade_submission(own, "Pass")

	def test_a_course_that_shares_the_assignment_does_not_let_its_staff_grade_their_own(self):
		grader = self._user("Shared Evaluator", Role.EVALUATOR, Role.INSTRUCTOR)
		shared = self._course_with_lessons(grader).name
		self._place_in_lesson(shared, "LMS Assignment", self.assignment)
		self._create_enrollment(grader, self.course)
		own = self.submit(grader)
		frappe.set_user(grader)
		self.assertFalse(get_assignment_submission(own)["can_grade_own"])
		with self.assertRaisesRegex(frappe.PermissionError, "your own submission"):
			grade_submission(own, "Pass")

	def test_every_door_records_the_grader_and_refuses_other_statuses(self):
		name = self.submit(self.student)
		frappe.set_user(self.evaluator)
		with self.assertRaisesRegex(frappe.ValidationError, "Pass, Fail or Not Graded"):
			frappe.client.set_value("LMS Assignment Submission", name, "status", "Not Applicable")
		frappe.client.set_value("LMS Assignment Submission", name, "status", "Pass")
		self.assertEqual(frappe.db.get_value("LMS Assignment Submission", name, "evaluator"), self.evaluator)

	def test_a_list_is_told_which_assignments_the_caller_may_delete(self):
		own = self._create_assignment(f"Own {frappe.generate_hash(length=6)}").name
		frappe.set_user(self.other_instructor)
		self.assertEqual(get_deletable_assessments("LMS Assignment", [own, self.assignment]), [])
		frappe.set_user("Administrator")
		self.assertEqual(
			get_deletable_assessments("LMS Assignment", [own, self.assignment]), [own, self.assignment]
		)

	def test_an_assignment_without_a_title_is_a_validation_error(self):
		doc = frappe.new_doc("LMS Assignment", type="Text", question="Q")
		with self.assertRaises(frappe.MandatoryError):
			doc.insert()

	def test_a_graded_answer_cannot_change(self):
		"""C-7."""
		name = self.submit(self.student)
		frappe.set_user(self.evaluator)
		grade_submission(name, "Fail")
		with self.assertRaisesRegex(frappe.ValidationError, "graded"):
			self.submit(self.student, "A better answer.")

	def test_a_missing_and_a_forbidden_name_get_one_answer(self):
		name = self.submit(self.student)
		frappe.set_user(self.outsider)
		for read, existing, missing in (
			(get_assignment, self.assignment, "no-such-assignment"),
			(get_assignment_submission, name, "no-such-submission"),
		):
			with self.assertRaises(frappe.PermissionError) as forbidden:
				read(existing)
			with self.assertRaises(frappe.PermissionError) as absent:
				read(missing)
			self.assertEqual(str(forbidden.exception), str(absent.exception))

	def test_a_learner_never_reads_the_model_answer(self):
		frappe.set_user(self.student)
		self.assertIsNone(get_assignment(self.assignment).get("answer"))
		self.assertFalse(frappe.has_permission("LMS Assignment", "read", self.assignment))
		frappe.set_user(self.evaluator)
		self.assertTrue(frappe.has_permission("LMS Assignment", "read", self.assignment))

	def test_staff_enrolled_as_learners_get_no_model_answer(self):
		self._create_enrollment(self.other_instructor, self.course)
		for user, answer in ((self.other_instructor, None), (self.evaluator, "The model answer.")):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(get_assignment(self.assignment).get("answer"), answer)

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

	def test_only_a_learner_the_exercise_reaches_reads_and_runs_it(self):
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			get_exercise(self.exercise)
		with patch(RUNNER, return_value=["5", "0"]) as runner, self.assertRaises(frappe.PermissionError):
			submit_exercise(self.exercise, "print(1)")
		runner.assert_not_called()
		frappe.set_user(self.student)
		self.assertTrue(get_exercise(self.exercise)["test_cases"])
		self.assertEqual(self.run_as(self.student, ["5", "0"])[0].status, "Passed")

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

	def test_generic_reads_give_a_learner_no_exercise_or_test_case(self):
		enrolled_staff = self._user("Enrolled Creator", Role.INSTRUCTOR)
		self._create_enrollment(enrolled_staff, self.course)
		cases = {"parent": "LMS Programming Exercise", "filters": {"parent": self.exercise}}
		reads = {
			"get": lambda: frappe.client.get("LMS Programming Exercise", self.exercise),
			"get_list": lambda: frappe.client.get_list(
				"LMS Programming Exercise", filters={"name": self.exercise}
			),
			"get_value": lambda: frappe.client.get_value(
				"LMS Test Case",
				"expected_output",
				{"parent": self.exercise},
				parent="LMS Programming Exercise",
			),
			"child get_list": lambda: frappe.client.get_list(
				"LMS Test Case", fields=["expected_output"], **cases
			),
		}
		for user in (self.student, enrolled_staff):
			frappe.set_user(user)
			for name, read in reads.items():
				with self.subTest(user=user, read=name):
					try:
						found = read()
					except frappe.PermissionError:
						continue
					self.assertFalse(found)
		frappe.set_user(self.instructor)
		self.assertEqual(len(reads["child get_list"]()), 2)

	def test_a_learner_reads_only_their_own_submission(self):
		classmate = self._user("Classmate")
		self._create_enrollment(classmate, self.course)
		name = self.run_as(self.student, ["5", "0"])[0].name
		for user in (classmate, self.outsider, self.other_instructor):
			frappe.set_user(user)
			with self.subTest(user=user):
				with self.assertRaises(frappe.PermissionError):
					get_submission(name)
				with self.assertRaises(frappe.PermissionError):
					frappe.client.get("LMS Programming Exercise Submission", name)
				self.assertEqual(get_own_submissions({"member": self.student}), [])
		for user in (self.student, self.instructor):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(get_submission(name)["test_cases"][1]["expected_output"], None)

	def test_a_missing_and_a_forbidden_submission_get_one_answer(self):
		name = self.run_as(self.student, ["5", "0"])[0].name
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError) as forbidden:
			get_submission(name)
		with self.assertRaises(frappe.PermissionError) as absent:
			get_submission("no-such-submission")
		self.assertEqual(str(forbidden.exception), str(absent.exception))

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

	def test_a_reviewer_cannot_hand_edit_a_verdict(self):
		submission = self.run_as(self.student, ["5", "1"])[0]
		row = {"input": "2 3", "output": "5", "expected_output": "5", "status": "Passed"}
		frappe.set_user(self.instructor)
		for values in ({"status": "Passed"}, {"test_cases": [row, row]}):
			with self.subTest(values=values), self.assertRaises(frappe.PermissionError):
				frappe.client.set_value("LMS Programming Exercise Submission", submission.name, values)
		frappe.set_user("Administrator")
		saved = frappe.get_doc("LMS Programming Exercise Submission", submission.name)
		self.assertEqual(
			(saved.status, [r.status for r in saved.test_cases]), ("Failed", ["Passed", "Failed"])
		)

	def test_an_unreachable_runner_saves_nothing(self):
		frappe.set_user(self.student)
		with patch("lms.lms.code_runner.requests.post", side_effect=requests.ConnectionError):
			with self.assertRaises(frappe.ValidationError):
				submit_exercise(self.exercise, "print(1)")
		self.assertFalse(frappe.db.exists("LMS Programming Exercise Submission", {"exercise": self.exercise}))

	def test_paused_runs_send_nothing_and_save_nothing(self):
		for user in (self.student, self.instructor, "Administrator"):
			frappe.set_user(user)
			with (
				self.subTest(user=user),
				patch(PAUSED, True),
				patch("lms.lms.code_runner.requests.post") as post,
			):
				with self.assertRaises(frappe.ValidationError):
					submit_exercise(self.exercise, "print(1)")
				with self.assertRaises(frappe.ValidationError):
					score_outputs(self.exercise, ["5", "0"])
				post.assert_not_called()
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("LMS Programming Exercise Submission", {"exercise": self.exercise}))

	def test_paused_runs_refuse_a_new_exercise_in_a_lesson_or_a_batch(self):
		batch = self._create_batch(
			self.course, self.instructor, f"Paused {frappe.generate_hash(length=6)}", self.evaluator
		)
		for user in (self.instructor, "Administrator"):
			frappe.set_user(user)
			with self.subTest(user=user), patch(PAUSED, True):
				with self.assertRaises(frappe.ValidationError):
					self._place_in_lesson(self.course, "LMS Programming Exercise", self.exercise)
				with self.assertRaises(frappe.ValidationError):
					add_batch_assessments(
						batch.name,
						[{"assessment_type": "LMS Programming Exercise", "assessment_name": self.exercise}],
					)

	def test_paused_runs_keep_an_exercise_a_lesson_already_has(self):
		lesson = self._place_in_lesson(self.course, "LMS Programming Exercise", self.exercise)
		with patch(PAUSED, True):
			lesson.save()
		self.assertEqual([row.assessment_name for row in lesson.assessments], [self.exercise])

	def test_a_numeric_or_missing_title_is_not_a_server_error(self):
		doc = {"doctype": "LMS Programming Exercise", "language": "Python", "problem_statement": "<p>x</p>"}
		doc["test_cases"] = [{"input": "1", "expected_output": "1", "hidden": 0}]
		with self.assertRaises(frappe.MandatoryError):
			frappe.get_doc(doc).insert()
		self.assertEqual(frappe.get_doc({**doc, "title": 12345}).insert().name, "12345")

	def test_only_an_author_or_moderator_deletes_an_exercise_with_its_submissions(self):
		self.run_as(self.student, ["5", "0"])
		# A placed exercise cannot be deleted; the placement is not what this tests.
		frappe.db.delete("LMS Lesson Assessment", {"assessment_name": self.exercise})
		for user in (self.other_instructor, self.evaluator):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				frappe.delete_doc("LMS Programming Exercise", self.exercise)
		frappe.set_user(self.instructor)
		frappe.delete_doc("LMS Programming Exercise", self.exercise)
		self.assertFalse(frappe.db.exists("LMS Programming Exercise Submission", {"exercise": self.exercise}))
		self.assertFalse(frappe.db.exists("LMS Programming Exercise", self.exercise))
