# Copyright (c) 2026, FOSS United and Contributors
# See license.txt
"""Ticket 73298, C-1, C-11: the quiz payload must not carry the answer key to a learner.

Authors normally write an explanation only on the correct option, so the mere
presence of `explanation_N` names the answer. Learners get their questions with
their attempt and an explanation only with an answer they checked.
"""

import frappe

from lms.lms.doctype.lms_question.lms_question import QUESTION_EXPLANATION_FIELDS
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import check_answer, start_quiz_attempt
from lms.lms.test_helpers import BaseTestUtils

EXPLANATION = "Because two plus two equals four."


class TestQuizAnswerDisclosure(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)

		cls.moderator = cls._create_user(f"qad-mod-{hash}@example.com", "Mo", "Derator", ["Moderator"])
		cls.author = cls._create_user(f"qad-auth-{hash}@example.com", "Ann", "Author", ["LMS Instructor"])
		cls.student = cls._create_user_with_other_email("Sam", ["LMS Student"])

		cls.course = cls._create_course(title=f"Answer Disclosure Course {hash}", instructor=cls.author.name)
		cls._create_enrollment(cls.student.name, cls.course.name)

		# The authoring pattern that leaks: one explanation, on the correct option.
		cls.question = frappe.new_doc("LMS Question")
		cls.question.update(
			{
				"question": f"What is 2+2? {hash}",
				"type": "Choices",
				"option_1": "Three",
				"is_correct_1": 0,
				"option_2": "Four",
				"is_correct_2": 1,
				"explanation_2": EXPLANATION,
			}
		)
		cls.question.save()

		cls.quiz = frappe.new_doc("LMS Quiz")
		cls.quiz.update(
			{
				"title": f"Answer Disclosure Quiz {hash}",
				"passing_percentage": 70,
				"show_answers": 0,
				"enable_scheduling": 0,
			}
		)
		cls.quiz.append("questions", {"question": cls.question.name, "marks": 5})
		cls.quiz.save()

		# `can_access_quiz` reaches a quiz only through a real placement now; the bare
		# LMS Quiz.course stamp reads as author-only.
		cls._place_in_lesson(cls.course.name, "LMS Quiz", cls.quiz.name)

	def _row(self, user):
		"""What `user` gets of the question: a learner with their attempt, staff with the quiz."""
		frappe.set_user(user)
		try:
			read = start_quiz_attempt if user == self.student.name else get_quiz_with_questions
			payload = read(self.quiz.name)
		finally:
			frappe.set_user("Administrator")
		return payload["questions_by_name"][self.question.name]

	def _submit(self, member):
		submission = frappe.new_doc("LMS Quiz Submission")
		submission.update(
			{
				"quiz": self.quiz.name,
				"member": member,
				"score": 5,
				"score_out_of": 5,
				"percentage": 100,
				"passing_percentage": 70,
			}
		)
		# Fixture setup: seeding a prior submission is the precondition under test,
		# not the thing being tested. The entitlement rule is exercised separately.
		# nosemgrep: lms-unjustified-ignore-permissions
		submission.insert(ignore_permissions=True)
		return submission

	def _set_show_answers(self, value):
		frappe.db.set_value("LMS Quiz", self.quiz.name, "show_answers", value)
		frappe.clear_document_cache("LMS Quiz", self.quiz.name)

	# -- the leak ---------------------------------------------------------

	def test_learner_who_has_not_submitted_gets_no_explanations(self):
		self.assertNotIn("Moderator", frappe.get_roles(self.student.name))
		self.assertNotIn("LMS Instructor", frappe.get_roles(self.student.name))
		self.assertFalse(
			frappe.db.exists("LMS Quiz Submission", {"quiz": self.quiz.name, "member": self.student.name})
		)

		row = self._row(self.student.name)
		self.assertEqual(
			[field for field in QUESTION_EXPLANATION_FIELDS if row.get(field)],
			[],
			"an explanation written only on the correct option names the answer",
		)
		self.assertEqual([key for key in row if key.startswith("explanation_")], [])

	def test_correctness_flags_stay_out_of_the_learner_payload(self):
		row = self._row(self.student.name)
		self.assertEqual([key for key in row if key.startswith("is_correct_")], [])
		# The control: the answer this payload must not give away.
		self.assertEqual(frappe.db.get_value("LMS Question", self.question.name, "is_correct_2"), 1)

	# -- no regression ----------------------------------------------------

	def test_learner_who_has_submitted_gets_no_explanations(self):
		"""On a quiz with attempts left they are the key to the next attempt."""
		submission = self._submit(self.student.name)
		try:
			self.assertNotIn("explanation_2", self._row(self.student.name))
		finally:
			# nosemgrep: lms-unjustified-ignore-permissions - removes a fixture this test made
			submission.delete(ignore_permissions=True)

	def test_learner_reads_no_question_without_an_attempt(self):
		frappe.set_user(self.student.name)
		try:
			payload = get_quiz_with_questions(self.quiz.name)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(payload["questions_by_name"], {})
		self.assertEqual([row.get("question_detail") for row in payload["quiz"]["questions"]], [None])

	def test_privileged_users_still_get_explanations(self):
		for case, user in (("moderator", self.moderator.name), ("course_creator", self.author.name)):
			with self.subTest(case=case):
				self.assertTrue(
					{"Moderator", "LMS Instructor"} & set(frappe.get_roles(user)),
					"this case is only meaningful for a privileged role",
				)
				self.assertEqual(self._row(user).get("explanation_2"), EXPLANATION)

	def test_show_answers_quiz_gives_the_explanations_with_a_checked_answer(self):
		self._set_show_answers(1)
		try:
			self.assertNotIn("explanation_2", self._row(self.student.name))
			frappe.set_user(self.student.name)
			checked = check_answer(self.quiz.name, self.question.name, ["Three"])
		finally:
			frappe.set_user("Administrator")
			self._set_show_answers(0)
		self.assertEqual(checked["explanations"].get("explanation_2"), EXPLANATION)
