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

	# Guards a chat thread of unrelated lines: the other person's replies are part of it, and
	# they are never what the learner taps. Checked in show_moment, which keeps a refused
	# exercise off the page; one the schema refused still reached the learner.
	def test_a_reply_belongs_to_a_chat_and_is_never_an_issue(self):
		from lms.lms.ai.tools import _reply_out_of_place

		def spot(cast, reply):
			return {
				"kind": "spot",
				"idea": 0,
				"prompt": "Tap what crosses the line.",
				"cast": cast,
				"segments": [
					{"text": "Is the release plan ready?", "is_issue": False, "time": "Mon 10:12 AM"},
					{"text": "Nearly, sending it by noon.", "is_issue": False, "from_you": True},
					{"text": "Come to my place and you get the lead.", "is_issue": True},
					{"text": "Let's keep it to the review.", "is_issue": False, "from_you": True},
					{"text": "I would rather keep this about work.", **reply},
				],
			}

		good = spot("fenwick", {"is_issue": False, "reply_from": "odalie"})
		self.assertEqual(TypeAdapter(Moment).validate_python(good).segments[4].reply_from, "odalie")
		self.assertIsNone(_reply_out_of_place(good))
		# A chat from someone outside the cast is still a chat: a reply from the cast belongs in it.
		nameless = {**spot(None, {"is_issue": False, "reply_from": "odalie"}), "sender": "A colleague"}
		self.assertEqual(TypeAdapter(Moment).validate_python(nameless).sender, "A colleague")
		self.assertIsNone(_reply_out_of_place(nameless))
		for cast, reply in (
			(None, {"is_issue": False, "reply_from": "odalie"}),
			("fenwick", {"is_issue": False, "reply_from": "fenwick"}),
			("fenwick", {"is_issue": True, "reply_from": "odalie"}),
		):
			self.assertTrue(_reply_out_of_place(spot(cast, reply)))
		self.assertIn("one conversation", prompts_text())

	# Guards an exercise that marks a right answer wrong: "ninety days" was offered against "three
	# months", and the learner who picked it was sent back to an idea they had.
	def test_no_wrong_piece_is_the_answer_in_other_units(self):
		from lms.lms.ai.tools import _answer_in_other_words, days_in, says_the_same

		def fill(extra, answer="three months"):
			return {"kind": "fill", "answers": [answer], "extra_pieces": extra}

		for same in ("ninety days", "90 days", "3 Months"):
			self.assertTrue(_answer_in_other_words(fill(["one month", same])))
		self.assertIsNone(_answer_in_other_words(fill(["one month", "six months", "the Presiding Officer"])))
		# A wrong piece may differ in when, with the same length: that is a real mistake to offer.
		self.assertIsNone(_answer_in_other_words(fill(["after three months"], "within three months")))
		self.assertTrue(says_the_same("within 90 days", "within three months"))

		build = {
			"kind": "build",
			"slots": [{"label": "Deadline", "answer": "two weeks"}],
			"extra_pieces": ["14 days"],
		}
		self.assertTrue(_answer_in_other_words(build))
		choose = {
			"kind": "choose",
			"options": [
				{"text": "File it within three months", "correct": True},
				{"text": "File it within ninety days", "correct": False},
				{"text": "File it within one month", "correct": False},
			],
		}
		self.assertTrue(_answer_in_other_words(choose))
		choose["options"][1]["text"] = "File it within six months"
		self.assertIsNone(_answer_in_other_words(choose))

		read = {
			"two weeks": 14,
			"14 days": 14,
			"twenty-one days": 21,
			"1 year": 360,
			"within three months": 90,
		}
		unread = ("soon", "one hundred twenty days", "two to three months", "hundred days")
		self.assertEqual({text: days_in(text) for text in read}, read)
		self.assertEqual([days_in(text) for text in unread], [None] * len(unread))
		for rule in ("the right answer said another way", "itself be the conduct", "what they find hard"):
			self.assertIn(rule, prompts_text())

	# Guards the learner seeing an exercise that was sent back: show_moment says NOT_SHOWN, which
	# the page keeps off screen.
	def test_a_refused_exercise_is_not_shown(self):
		from unittest.mock import patch

		from lms.lms.ai import tools

		fill = {
			"kind": "fill",
			"idea": 0,
			"prompt": "Complete the rule",
			"text": "A complaint goes to the IC within ___.",
			"answers": ["three months"],
			"extra_pieces": ["ninety days"],
		}
		moment = TypeAdapter(Moment).validate_python(fill)
		ctx = frappe._dict(session_id="session-x")
		call = (
			getattr(tools.show_moment, "fn", None)
			or getattr(tools.show_moment, "func", None)
			or tools.show_moment
		)
		with (
			patch.object(tools, "_exercises_agreed", return_value=True),
			patch.object(tools, "_claim_turn_moment", return_value=True) as claimed,
		):
			answer = call(moment, ctx=ctx)
		self.assertTrue(answer.startswith(tools.NOT_SHOWN))
		claimed.assert_not_called()

	# Guards an exercise that answers itself: "The Quality team checks this target at ___" for
	# "quality audits", and "every audit must log ___" for "audits".
	def test_a_fill_whose_sentence_repeats_its_answer_is_sent_back(self):
		from lms.lms.ai.tools import _blank_given_away

		def fill(text, answers, prompt="Complete the rule"):
			return {"kind": "fill", "prompt": prompt, "text": text, "answers": answers}

		self.assertTrue(
			_blank_given_away(
				fill(
					"Every audit must log ___ of its issues. The Quality team checks this target at ___.",
					["all", "quality audits"],
				)
			)
		)
		self.assertTrue(
			_blank_given_away(fill("A complaint goes to the ___.", ["IC"], "Who takes a complaint?")) is None
		)
		self.assertTrue(
			_blank_given_away(fill("Report a breach within ___ hours.", ["6"], "Breach reports")) is None
		)
		self.assertTrue(
			_blank_given_away(fill("Send it to ___.", ["the Security Team"], "Who gets a security report?"))
		)
		# A unit says nothing on its own: the blank asks for the number.
		self.assertIsNone(
			_blank_given_away(
				fill(
					"Report a complaint within ___, and the committee replies within 10 days.",
					["90 days"],
					"Complaint deadlines",
				)
			)
		)
		self.assertIsNone(
			_blank_given_away(
				fill("Reply within ___, and escalate within 2 business days.", ["5 business days"], "Replies")
			)
		)
		# A shared topic word alone gives nothing away.
		self.assertIsNone(
			_blank_given_away(
				fill(
					"Tell the ___ about any data breach.",
					["data protection officer"],
					"Who hears of a breach?",
				)
			)
		)
		self.assertIn("no word of the answer appears around it", " ".join(prompts_text().split()))

	# Guards a Group them item that points to a group by its name: "Reporting on how the ISMS is
	# performing to top management" beside a "Top management" group.
	def test_a_group_item_that_says_a_group_name_is_sent_back(self):
		from lms.lms.ai.tools import _item_names_a_group

		def sort(buckets, *items):
			return {
				"kind": "sort",
				"prompt": "Who handles each of these?",
				"buckets": buckets,
				"items": [{"text": text, "bucket": 0} for text in items],
			}

		owners = ["Top management", "Your functional owner"]
		self.assertTrue(
			_item_names_a_group(sort(owners, "Reporting on how the ISMS is performing to top management"))
		)
		self.assertIsNone(
			_item_names_a_group(sort(owners, "Making sure ISMS roles are assigned and understood"))
		)
		# A one word name is too common to point anywhere.
		self.assertIsNone(_item_names_a_group(sort(["Yes", "No"], "No one else saw the message")))
		self.assertIn("never says a group's name", " ".join(prompts_text().split()))

	# Guards a chat that reads as a list of lines: every Spot it chat has the learner's own side of
	# the conversation, and a time on its first message.
	def test_a_chat_goes_both_ways_and_starts_with_a_time(self):
		from lms.lms.ai.tools import _reply_out_of_place

		def chat(*segments):
			return {
				"kind": "spot",
				"idea": 0,
				"prompt": "Tap what crosses the line.",
				"sender": "A colleague",
				"segments": list(segments),
			}

		first = {"text": "Release notes are ready.", "is_issue": False, "time": "Mon 10:12 AM"}
		mine = {"text": "Thanks, reading now.", "is_issue": False, "from_you": True}
		issue = {"text": "That blue top suits you.", "is_issue": True}
		later = {"text": "Drink after standup?", "is_issue": True, "time": "Tue 9:40 AM"}
		self.assertIsNone(_reply_out_of_place(chat(first, mine, issue, mine, later)))
		self.assertIn("from_you", _reply_out_of_place(chat(first, issue, later)))
		untimed = {**first, "time": None}
		self.assertIn("time", _reply_out_of_place(chat(untimed, mine, issue, mine)))
		self.assertTrue(_reply_out_of_place(chat(first, mine, {**issue, "from_you": True}, mine)))
		# A scene or a document is not a chat: no replies, no times asked for.
		scene = {
			"kind": "spot",
			"idea": 0,
			"prompt": "Tap the risks.",
			"segments": [issue, {"text": "A tidy desk.", "is_issue": False}],
		}
		self.assertIsNone(_reply_out_of_place(scene))
		self.assertTrue(_reply_out_of_place({**scene, "segments": [issue, mine]}))
		self.assertIn("Every chat goes both ways", " ".join(prompts_text().split()))
		self.assertIn("The whole chat agrees with itself", " ".join(prompts_text().split()))


def prompts_text() -> str:
	from lms.lms.ai import prompts

	return prompts.TUTOR


class TestLearnerNotNamed(BaseTestUtils):
	"""The learner is "you" in an exercise: their own name never stands for someone else."""

	def test_an_exercise_with_the_learners_name_is_sent_back(self):
		from unittest.mock import patch

		from lms.lms.ai import tools

		reply = {
			"kind": "reply",
			"idea": 5,
			"prompt": "What do you say to Jannat in this moment?",
			"message": "You complained about a colleague last month.",
			"criteria": ["Says it is retaliation", "Says to report it to the IC"],
		}
		names = {"Flow Session": "learner@example.com", "User": "Jannat"}
		with patch.object(frappe.db, "get_value", side_effect=lambda doctype, *a, **k: names[doctype]):
			self.assertIn("Jannat is the learner", tools._learner_named("S1", reply))
			reply["prompt"] = "What do you do?"
			self.assertIsNone(tools._learner_named("S1", reply))
			# At the start of a sentence a name like Mark is a plain word.
			names["User"] = "Mark"
			reply["prompt"] = "Mark the email as phishing. Will you report it?"
			self.assertIsNone(tools._learner_named("S1", reply))
			# A month or a place outside the question is not the learner.
			names["User"] = "May"
			reply["prompt"] = "What is due on 31 May?"
			reply["message"] = "Hi, May the team know by Friday?"
			self.assertIsNone(tools._learner_named("S1", reply))
			# Sign-up can keep the whole name in first_name.
			names["User"] = "Jannat Patel"
			reply["prompt"] = "What do you say to Jannat in this moment?"
			self.assertIn("Jannat is the learner", tools._learner_named("S1", reply))
