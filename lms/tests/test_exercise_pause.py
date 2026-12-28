from unittest.mock import patch

import frappe

from lms.lms.api import create_programming_exercise_submission, evaluate_programming_exercise
from lms.lms.test_helpers import BaseTestUtils

PAUSED = "lms.lms.code_runner.RUNS_PAUSED"
EXERCISE = "LMS Programming Exercise"


class TestExercisePause(BaseTestUtils):
	"""While runs are paused, no run is scored or saved, and no exercise is
	added to a lesson or a batch. BaseTestUtils turns the pause off; each test here
	turns it on."""

	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=8)
		self.instructor = self._create_user(
			f"pause-instructor-{suffix}@example.com", "Pause", "Instructor", roles=["Course Creator"]
		).name
		self.student = self._create_user(
			f"pause-student-{suffix}@example.com", "Pause", "Student", roles=["LMS Student"]
		).name
		evaluator = self._create_user(
			f"pause-evaluator-{suffix}@example.com", "Pause", "Evaluator", roles=["Batch Evaluator"]
		).name
		self.evaluator = self._create_evaluator(evaluator).name
		self.course = self._create_course(title=f"Pause Course {suffix}", instructor=self.instructor).name
		self.exercise = self._create_programming_exercise(title=f"Pause Exercise {suffix}").name
		self.other_exercise = self._create_programming_exercise(title=f"Pause Other {suffix}").name
		self.lesson = self._place_in_lesson(self.course, EXERCISE, self.exercise)
		self._create_enrollment(self.student, self.course)

	def test_paused_runs_score_nothing_and_save_nothing(self):
		for user in (self.student, self.instructor, "Administrator"):
			frappe.set_user(user)
			with self.subTest(user=user), patch(PAUSED, True):
				with self.assertRaises(frappe.ValidationError):
					evaluate_programming_exercise(self.exercise, ["3", "12"])
		# A learner's role cannot call the save at all, so it is tried as staff.
		for user in (self.instructor, "Administrator"):
			frappe.set_user(user)
			with self.subTest(user=user), patch(PAUSED, True):
				with self.assertRaises(frappe.ValidationError):
					create_programming_exercise_submission(self.exercise, "new", "print(1)", [])
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("LMS Programming Exercise Submission", {"exercise": self.exercise}))

	def test_paused_runs_refuse_a_new_exercise_in_a_lesson(self):
		for user in (self.instructor, "Administrator"):
			frappe.set_user(user)
			with self.subTest(user=user), patch(PAUSED, True), self.assertRaises(frappe.ValidationError):
				self._place_in_lesson(self.course, EXERCISE, self.other_exercise)

	def test_paused_runs_refuse_a_new_exercise_in_a_batch(self):
		batch = self._create_batch(
			self.course, self.instructor, f"Pause Batch {frappe.generate_hash(length=6)}", self.evaluator
		)
		row = {"assessment_type": EXERCISE, "assessment_name": self.exercise}
		with patch(PAUSED, True):
			batch.append("assessment", row)
			self.assertRaises(frappe.ValidationError, batch.save)

			new_batch = frappe.copy_doc(batch)
			new_batch.title = f"Pause New Batch {frappe.generate_hash(length=6)}"
			self.assertRaises(frappe.ValidationError, new_batch.insert)

	def test_paused_runs_keep_an_exercise_a_lesson_or_a_batch_already_has(self):
		batch = self._create_batch(
			self.course, self.instructor, f"Pause Batch {frappe.generate_hash(length=6)}", self.evaluator
		)
		batch.append("assessment", {"assessment_type": EXERCISE, "assessment_name": self.exercise})
		batch.save()
		with patch(PAUSED, True):
			self.lesson.save()
			batch.save()
		self.assertEqual([row.assessment_name for row in batch.assessment], [self.exercise])
