# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe

from lms.lms.ai import check_questions, course_learning, course_plan
from lms.lms.ai.tools import MIN_QUESTION_BANK
from lms.lms.test_course_plan import _plan
from lms.lms.test_helpers import BaseTestUtils

# Every new bank holds at least this many; the course here has fewer than 13 key ideas.
BANK = MIN_QUESTION_BANK


def _full_bank(count: int = BANK) -> list[dict]:
	return [_question(f"Question {i}") for i in range(count)]


def _question(text: str, **changes) -> dict:
	question = {
		"idea": 0,
		"question": text,
		"options": ["Tell the fire warden", "Tell your manager", "Tell the front desk", "Tell security"],
		"answer_index": 0,
		"explanation": "The fire warden keeps the count.",
	}
	return {**question, **changes}


class TestCheckQuestions(BaseTestUtils):
	"""A check's questions are written again without touching the quiz learners already took."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.course = course_plan.create(goal="Leave the building safely")
		self.course = course_plan.apply_plan(self.course, _plan())
		self.addCleanup(self._remove_course)
		lessons = {row["kind"]: row for row in course_learning.plan_lessons(self.course)}
		self.check = lessons["quiz"]["name"]
		self.quiz = lessons["quiz"]["quiz"]["name"]

	def _remove_course(self):
		frappe.set_user("Administrator")
		frappe.db.delete("LMS Quiz Submission", {"quiz": self.quiz})
		course_plan.clear_outline(self.course)
		frappe.delete_doc("LMS Course", self.course, force=True)

	def _bank(self) -> list[str]:
		return frappe.get_all(
			"LMS Quiz Question", {"parent": self.quiz}, pluck="question", order_by="idx asc"
		)

	def test_the_quiz_stays_and_its_bank_is_replaced(self):
		old = self._bank()
		saved = check_questions.replace(self.check, "s1", _full_bank())
		self.assertEqual(saved, BANK)
		new = self._bank()
		self.assertEqual(len(new), BANK)
		self.assertFalse(set(old) & set(new))
		self.assertEqual(course_learning.plan_lessons(self.course)[-1]["quiz"]["name"], self.quiz)
		self.assertFalse(any(frappe.db.exists("LMS Question", name) for name in old))
		self.assertEqual(frappe.db.get_value("LMS Question", new[0], "is_correct_1"), 1)

	def test_a_question_a_learner_answered_is_kept_for_their_attempt(self):
		answered = self._bank()[0]
		frappe.get_doc(
			{
				"doctype": "LMS Quiz Submission",
				"quiz": self.quiz,
				"member": "Administrator",
				"score": 1,
				"score_out_of": 2,
				"percentage": 50,
				"passing_percentage": 80,
				"result": [{"question_name": answered, "answer": "x", "is_correct": 1}],
			}
		).insert()
		check_questions.replace(self.check, "s2", _full_bank())
		self.assertTrue(frappe.db.exists("LMS Question", answered))
		self.assertNotIn(answered, self._bank())
		self.assertEqual(frappe.db.count("LMS Quiz Submission", {"quiz": self.quiz}), 1)

	def test_an_attempt_opened_before_the_rewrite_is_not_held_to_the_old_questions(self):
		from lms.lms.ai import quiz_pick

		key = quiz_pick._key(self.quiz, "Administrator")
		frappe.cache.set_value(key, self._bank()[:1])
		check_questions.replace(self.check, "s8", _full_bank())
		self.assertIsNone(quiz_pick.picked_for(self.quiz, "Administrator"))

	def test_each_learner_still_gets_the_number_the_plan_tab_set(self):
		# 2 of 2 turns the quiz's own limit off; the course remembers the 2.
		course_learning.save_check(self.check, "Check", 2)
		self.assertEqual(frappe.db.get_value("LMS Quiz", self.quiz, "limit_questions_to"), 0)
		check_questions.replace(self.check, "s9", _full_bank())
		self.assertEqual(frappe.db.get_value("LMS Quiz", self.quiz, "limit_questions_to"), 2)

	def test_a_limit_the_new_bank_cannot_meet_is_lifted(self):
		frappe.db.set_value("LMS Quiz", self.quiz, "limit_questions_to", BANK + 5)
		frappe.db.set_value("LMS Course", self.course, "check_questions", BANK + 5)
		check_questions.replace(self.check, "s3", _full_bank())
		self.assertEqual(frappe.db.get_value("LMS Quiz", self.quiz, "limit_questions_to"), 0)

	def test_incomplete_questions_are_sent_back_and_the_bank_is_untouched(self):
		old = self._bank()
		broken = [
			_question("No right answer", answer_index=9),
			_question("Two options", options=["Yes", "No"]),
			_question("Wrong idea", idea=4),
			_question("Fine"),
		]
		self.assertRaises(frappe.ValidationError, check_questions.replace, self.check, "s4", broken)
		self.assertEqual(self._bank(), old)

	def test_a_right_option_far_longer_than_the_rest_is_sent_back(self):
		old = self._bank()
		telling = _question(
			"Who keeps the count?",
			options=[
				"Tell the fire warden, who keeps the count of everyone at the assembly point",
				"Tell your manager",
				"Tell the front desk",
			],
		)
		questions = [telling, *_full_bank(BANK - 1)]
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Who keeps the count",
			check_questions.replace,
			self.check,
			"s7",
			questions,
		)
		self.assertEqual(self._bank(), old)

	# Guards a graded check that marks a right answer wrong: "within 90 days" offered against
	# "within three months".
	def test_a_wrong_option_that_is_the_answer_in_other_units_is_sent_back(self):
		old = self._bank()
		twice = _question(
			"By when must a complaint be filed?",
			options=["Within three months", "Within 90 days", "Within one month", "After three months"],
		)
		questions = [twice, *_full_bank(BANK - 1)]
		self.assertRaisesRegex(
			frappe.ValidationError,
			"By when must a complaint be filed",
			check_questions.replace,
			self.check,
			"s8",
			questions,
		)
		self.assertEqual(self._bank(), old)
		# A deadline that is really different, or that differs in when, is a fair wrong option.
		twice["options"][1] = "Within six months"
		check_questions.replace(self.check, "s9", questions)
		self.assertNotEqual(self._bank(), old)

	def test_a_bank_of_fewer_than_twenty_five_is_sent_back(self):
		old = self._bank()
		self.assertRaisesRegex(
			frappe.ValidationError,
			f"write at least {BANK}",
			check_questions.replace,
			self.check,
			"s10",
			_full_bank(BANK - 1),
		)
		self.assertEqual(self._bank(), old)

	def test_only_a_check_the_plan_wrote_is_rewritten(self):
		frappe.db.set_value("LMS Quiz", self.quiz, "drafted_for_course", None)
		self.assertRaises(
			frappe.ValidationError, check_questions.replace, self.check, "s5", [_question("Q")] * 3
		)
		frappe.db.set_value("LMS Quiz", self.quiz, "drafted_for_course", self.course)

	def test_the_page_hears_when_the_questions_are_in(self):
		check_questions.replace(self.check, "s6", _full_bank())
		self.assertEqual(check_questions.state("s6"), {"running": False, "error": None})
