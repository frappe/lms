import json

import frappe
from pydantic import TypeAdapter, ValidationError

from lms.lms.ai.tools import Moment
from lms.lms.test_helpers import BaseTestUtils

MOMENTS = [
	{
		"kind": "sort",
		"idea": 0,
		"prompt": "Where does each one go?",
		"buckets": ["Report to the IC", "Handle with your manager"],
		"items": [{"text": "Comments on your clothes", "bucket": 0}],
	},
	{
		"kind": "match",
		"idea": 0,
		"prompt": "Who has how long?",
		"pairs": [{"left": "The employer acts", "right": "One month"}],
	},
	{
		"kind": "fill",
		"idea": 0,
		"prompt": "Complete the rule",
		"text": "A complaint goes to the IC within ___.",
		"answers": ["three months"],
	},
	{
		"kind": "reply",
		"idea": 0,
		"prompt": "What do you say?",
		"message": "Who complained?",
		"cast": "quilla",
		"criteria": ["Keeps the names private"],
	},
]


class TestMomentKinds(BaseTestUtils):
	"""The tutor's exercise tool accepts the four new kinds and still refuses an unknown one."""

	def test_each_new_kind_parses(self):
		adapter = TypeAdapter(Moment)
		for moment in MOMENTS:
			self.assertEqual(adapter.validate_python(moment).kind, moment["kind"])

	def test_a_sort_item_must_point_at_a_real_bucket(self):
		moment = dict(MOMENTS[0], items=[{"text": "x", "bucket": 2}])
		with self.assertRaises(ValidationError):
			TypeAdapter(Moment).validate_python(moment)

	def test_a_fill_needs_one_answer_per_blank(self):
		for text, answers in (
			("No blank here", ["x"]),
			("One ___ and two ___", ["x"]),
			("Short __ dash", ["x"]),
		):
			with self.assertRaises(ValidationError, msg=text):
				TypeAdapter(Moment).validate_python(dict(MOMENTS[2], text=text, answers=answers))

	def test_an_unknown_kind_is_refused(self):
		with self.assertRaises(ValidationError):
			TypeAdapter(Moment).validate_python({"kind": "dance", "idea": 0, "prompt": "x"})

	# Guards a lesson begun before the bet exercise was retired: it still holds the tool as it
	# was, and a bet call the validator refused would leave the learner with no exercise.
	def test_a_bet_from_a_lesson_already_running_is_still_taken(self):
		from lms.lms.ai import prompts

		bet = {
			"kind": "bet",
			"idea": 0,
			"question": "Within what period must a complaint be filed?",
			"options": [{"text": "One month", "correct": False}, {"text": "Three months", "correct": True}],
		}
		self.assertEqual(TypeAdapter(Moment).validate_python(bet).kind, "bet")
		self.assertNotIn("- bet:", prompts.TUTOR)
