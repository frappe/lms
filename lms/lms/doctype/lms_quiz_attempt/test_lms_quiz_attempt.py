# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import json

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions, submit_quiz
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import (
	check_answer,
	get_open_attempt,
	start_quiz_attempt,
)
from lms.lms.test_helpers import BaseTestUtils

WRONG, RIGHT = "Option 2", "Option 1"


class TestQuizAttempt(BaseTestUtils):
	"""The quiz attempt rules hold on the server, for a learner whose email is not their ID."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		cls.student = cls._create_user_with_other_email("Attempt", ["LMS Student"]).name
		instructor = cls._create_user_with_other_email("Quiz Instructor", ["Course Creator"]).name
		cls.questions = [question.name for question in cls._create_quiz_questions()]
		quiz = cls._create_quiz([frappe._dict(name=name) for name in cls.questions], f"Attempt Quiz {suffix}")
		quiz.update({"show_answers": 1, "duration": "10", "shuffle_questions": 1, "limit_questions_to": 2})
		quiz.save()
		cls.quiz = quiz.name
		course = cls._create_course(title=f"Attempt Course {suffix}", instructor=instructor).name
		cls._place_in_lesson(course, "LMS Quiz", cls.quiz)
		cls._create_enrollment(cls.student, course)

	def setUp(self):
		super().setUp()
		frappe.set_user(self.student)

	def submit(self, answers: dict[str, str]) -> dict:
		results = [{"question_name": question, "answer": [answer]} for question, answer in answers.items()]
		return submit_quiz(self.quiz, json.dumps(results))

	def test_a_learner_cannot_submit_without_starting(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Start the quiz"):
			self.submit({})

	def test_the_first_checked_answer_counts(self):
		# C-1: checking with no answer revealed the key, and submit scored whatever came next.
		drawn = start_quiz_attempt(self.quiz)["questions"]
		check_answer(self.quiz, drawn[0], [])
		with self.assertRaisesRegex(frappe.ValidationError, "already checked"):
			check_answer(self.quiz, drawn[0], [RIGHT])

		result = self.submit(dict.fromkeys(drawn, RIGHT))

		self.assertEqual((result["correct"], result["score"]), (1, 5))

	def test_only_the_drawn_questions_are_scored(self):
		# C-6: with a limit, the learner chose which questions counted.
		drawn = start_quiz_attempt(self.quiz)["questions"]
		left_out = next(question for question in self.questions if question not in drawn)

		with self.assertRaisesRegex(frappe.ValidationError, "questions of your attempt"):
			self.submit({left_out: RIGHT, drawn[0]: RIGHT})

	def test_after_the_time_limit_only_checked_answers_count(self):
		# C-5: the time limit lived in the browser.
		drawn = start_quiz_attempt(self.quiz)["questions"]
		check_answer(self.quiz, drawn[0], [RIGHT])
		frappe.db.set_value(
			"LMS Quiz Attempt",
			get_open_attempt(self.quiz).name,
			"deadline",
			add_to_date(now_datetime(), hours=-1),
		)

		result = self.submit(dict.fromkeys(drawn, RIGHT))

		submission = frappe.db.get_value("LMS Quiz Submission", result["submission"], "submission_reason")
		self.assertEqual((result["score"], submission), (5, "timer_expired"))

	def test_an_expired_last_attempt_is_recorded_and_no_new_one_starts(self):
		frappe.db.set_value("LMS Quiz", self.quiz, "max_attempts", 1)
		start_quiz_attempt(self.quiz)
		attempt = get_open_attempt(self.quiz).name
		frappe.db.set_value("LMS Quiz Attempt", attempt, "deadline", add_to_date(now_datetime(), hours=-1))

		started = start_quiz_attempt(self.quiz)

		submission = started["expired_result"]["submission"]
		self.assertEqual(
			frappe.db.get_value("LMS Quiz Submission", submission, "submission_reason"), "timer_expired"
		)
		self.assertIsNone(get_open_attempt(self.quiz))

	def test_a_submitted_attempt_leaves_no_deleted_document(self):
		drawn = start_quiz_attempt(self.quiz)["questions"]
		attempt = get_open_attempt(self.quiz).name

		self.submit(dict.fromkeys(drawn, RIGHT))

		self.assertFalse(
			frappe.db.exists(
				"Deleted Document", {"deleted_doctype": "LMS Quiz Attempt", "deleted_name": attempt}
			)
		)

	def test_a_resumed_attempt_keeps_its_draw_and_clock(self):
		first = start_quiz_attempt(self.quiz)
		again = start_quiz_attempt(self.quiz)

		self.assertEqual(first["questions"], again["questions"])
		self.assertLessEqual(again["seconds_left"], 600)

	def test_a_staff_member_enrolled_elsewhere_gets_no_answer_key(self):
		# C-11: explanations went to every Course Creator, whatever quiz it was.
		frappe.set_user("Administrator")
		creator = self._create_user_with_other_email("Enrolled Creator", ["Course Creator"]).name
		course = frappe.db.get_value("LMS Enrollment", {"member": self.student}, "course")
		self._create_enrollment(creator, course)
		frappe.set_user(creator)

		self.assertEqual(get_quiz_with_questions(self.quiz)["questions_by_name"], {})
