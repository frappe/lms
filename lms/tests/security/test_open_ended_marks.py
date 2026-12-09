# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""An open-ended answer scores nothing until an evaluator grades it, whatever
marks the page sends along with it."""

import json

import frappe

from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import grade_quiz_submission
from lms.lms.test_helpers import BaseTestUtils, submit_quiz_attempt


class TestOpenEndedMarks(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.learner = cls._create_user_with_other_email("Learner", ["LMS Student"]).name
		cls.instructor = cls._create_user_with_other_email("Grader", ["LMS Instructor", "LMS Evaluator"]).name
		cls.course = cls._create_course(title=f"Open Ended Course {hash}", instructor=cls.instructor).name

		question = frappe.new_doc("LMS Question")
		question.update({"question": f"Explain it {hash}", "type": "Open Ended"})
		question.save()
		cls.question = question.name

		quiz = frappe.new_doc("LMS Quiz")
		quiz.update({"title": f"Open Ended Quiz {hash}", "passing_percentage": 50, "total_marks": 5})
		quiz.append("questions", {"question": question.name, "marks": 5})
		quiz.save()
		cls.quiz = quiz.name
		cls.lesson = cls._place_in_lesson(cls.course, "LMS Quiz", cls.quiz).name
		# The stamp is what save_progress_after_quiz reads to find the lesson.
		cls._stamp_legacy_quiz_placement(cls.quiz, cls.course, cls.lesson)
		cls._create_enrollment(cls.learner, cls.course)
		# The lesson stays open only while open-ended quizzes must be passed.
		for field in ("enforce_quiz_completion", "enforce_open_ended_quiz_passing"):
			frappe.db.set_single_value("LMS Settings", field, 1)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")

	def test_marks_sent_with_an_open_ended_answer_do_not_count(self):
		frappe.set_user(self.learner)
		results = [
			{
				"question_name": self.question,
				"answer": ["Because it is."],
				"marks": 5,
				"marks_out_of": 5,
				"is_correct": 1,
			}
		]
		result = submit_quiz_attempt(self.quiz, json.dumps(results))

		submission = frappe.get_doc("LMS Quiz Submission", result["submission"])
		self.assertEqual([row.marks for row in submission.result], [0])
		self.assertEqual(submission.score, 0)
		self.assertEqual(submission.percentage, 0)
		self.assertFalse(result["pass"])
		self.assertTrue(result["is_open_ended"])
		self.assertFalse(
			frappe.db.exists(
				"LMS Course Progress", {"member": self.learner, "lesson": self.lesson, "status": "Complete"}
			)
		)

	def answer(self, member: str) -> str:
		frappe.set_user(member)
		result = submit_quiz_attempt(
			self.quiz, json.dumps([{"question_name": self.question, "answer": ["x"]}])
		)
		frappe.set_user("Administrator")
		return result["submission"]

	def grade(self, grader: str, submission: str, marks: int) -> dict:
		row = frappe.db.get_value("LMS Quiz Result", {"parent": submission}, "name")
		frappe.set_user(grader)
		return grade_quiz_submission(submission, {row: marks})

	def test_the_course_instructor_grades_an_open_ended_answer(self):
		# C-2: only System Manager held write, so nobody else could grade.
		submission = self.answer(self.learner)

		graded = self.grade(self.instructor, submission, 4)

		self.assertEqual((graded["score"], graded["percentage"]), (4, 80))
		self.assertTrue(
			frappe.db.exists(
				"LMS Course Progress", {"member": self.learner, "lesson": self.lesson, "status": "Complete"}
			)
		)

	def test_the_graded_submission_names_the_learner_by_username(self):
		graded = self.grade(self.instructor, self.answer(self.learner), 4)

		self.assertEqual(graded["username"], frappe.db.get_value("User", self.learner, "username"))
		payload = json.dumps(graded, default=str)
		for user_id in (self.learner, self.instructor):
			self.assertNotIn(user_id, payload)

	def test_a_grader_cannot_grade_their_own_submission(self):
		self._create_enrollment(self.instructor, self.course)
		submission = self.answer(self.instructor)

		with self.assertRaises(frappe.PermissionError):
			self.grade(self.instructor, submission, 5)

	def test_staff_of_another_course_cannot_grade(self):
		outsider = self._create_user_with_other_email("Other Grader", ["LMS Instructor"]).name
		submission = self.answer(self.learner)

		with self.assertRaises(frappe.PermissionError):
			self.grade(outsider, submission, 5)

	def test_an_instructor_who_is_not_a_batch_evaluator_cannot_grade(self):
		submission = self.answer(self.learner)
		user = frappe.get_doc("User", self.instructor)
		user.remove_roles("LMS Evaluator")
		try:
			with self.assertRaisesRegex(frappe.PermissionError, "Only evaluators"):
				self.grade(self.instructor, submission, 5)
		finally:
			frappe.set_user("Administrator")
			user.add_roles("LMS Evaluator")
