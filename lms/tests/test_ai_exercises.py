from unittest.mock import patch

import frappe
from frappe.flow.lib.tool import ToolContext
from frappe.tests import IntegrationTestCase

from lms.lms.ai import course_learning, one_question, tools


class TestOneQuestion(IntegrationTestCase):
	"""A turn that asks more than one thing reaches the learner asking only the first."""

	def setUp(self):
		frappe.cache.delete_value(one_question._seen_key("one-q-session"))
		frappe.cache.delete_value(one_question._given_away_key("one-q-session"))

	def _check(self, replies: list[str], teaching: bool = False) -> dict:
		with patch.object(one_question, "_latest_turn", return_value=replies):
			return one_question.check_turn("one-q-session", teaching=teaching)

	# Guards Lumi telling a deadline and asking it back at once, seen in a POSH lesson.
	def test_a_lesson_question_the_turn_just_answered_is_cut(self):
		told = (
			"Fair enough, I'll walk you through it. The IC member who receives the complaint must pass "
			"it to the Internal Committee within 24 hours.\n\nSay a colleague files a complaint with "
			"an IC member on Monday morning. By when must that member pass it to the IC?"
		)
		shown = self._check([told], teaching=True)[told]
		self.assertTrue(shown.endswith("within 24 hours."))
		self.assertNotIn("Monday", shown)
		sent = one_question.with_what_they_saw("one-q-session", "ok")
		self.assertIn("By when must that member pass it to the IC?", sent)

		# Told in one message, asked in the next of the same turn.
		first = "Once the inquiry is complete, the IC has 5 days to send the report to everyone."
		second = "If the inquiry finishes on 1 June, by what date must the report reach all parties?"
		self.assertEqual(self._check([first, second], teaching=True), {second: ""})

		# A role-play character may ask what it likes.
		self.assertEqual(self._check([told]), {})

	def test_a_lesson_question_on_something_not_told_stays(self):
		for reply in (
			"Nailed it, 3 months is right to file the complaint. How long does the respondent have to reply?",
			"The report goes out within 5 days. How long does the respondent have to reply?",
			"How long does the IC have to finish an inquiry?",
			"The complaint must be filed within 3 months. How long does the IC have to finish the inquiry into the complaint?",
			"If she filed it a week ago, how many days does she have left?",
			"Passwords expire every 90 days. What day-to-day habits keep your password safe?",
		):
			self.assertEqual(self._check([reply], teaching=True), {}, reply)

	def test_teaching_before_a_cut_question_stays(self):
		first = "Once the inquiry is complete, the IC has 5 days to send the report."
		second = "Both parties get a copy, and they can appeal. If the inquiry ends on 1 June, by what date must the report reach them?"
		self.assertEqual(
			self._check([first, second], teaching=True),
			{second: "Both parties get a copy, and they can appeal."},
		)

	def test_the_tutor_hears_of_a_cut_question_only_when_one_was_cut(self):
		self._check(["Spot on, you caught both. I'll confirm that idea now."])
		self.assertEqual(one_question.with_what_they_saw("one-q-session", "ok"), "ok")
		first = (
			"The IC has 5 days to send the report once the inquiry ends. "
			"By what date must the report go out if the inquiry ends on 1 June?"
		)
		self._check([first, "And who receives it?"], teaching=True)
		sent = one_question.with_what_they_saw("one-q-session", "ok")
		self.assertIn("was not shown", sent)
		self.assertIn("shortened", sent)

	def test_a_second_ask_after_that_is_cut(self):
		self.assertEqual(
			one_question.one_ask(
				"How long does the IC have to finish, and after that how many days for the report?"
			),
			"How long does the IC have to finish?",
		)

	def test_a_dot_inside_a_word_or_number_ends_no_sentence(self):
		self.assertEqual(
			one_question.without_narration(
				"Spot on, the register is on frappe.io and is kept for 2.5 years. I'll tick that off."
			),
			"Spot on, the register is on frappe.io and is kept for 2.5 years.",
		)
		self.assertEqual(
			one_question.one_ask("Right. Which register, the one on frappe.io? And who keeps it?"),
			"Right. Which register, the one on frappe.io?",
		)

	# Guards the tutor reading out its own checklist to the learner, while "Only two days are left
	# to report it" is teaching and stays.
	def test_a_line_that_says_what_is_left_is_dropped(self):
		self.assertEqual(
			one_question.without_narration("Nice. Just one more idea to go. When does the clock start?"),
			"Nice. When does the clock start?",
		)
		for rule in (
			"If any budget is left, return it to Finance.",
			"Good point. Only two days are left to report it.",
			"The last idea is that you report within 24 hours, in writing.",
		):
			self.assertEqual(one_question.without_narration(rule), rule)

	def test_a_dropped_line_keeps_the_line_breaks_around_it(self):
		self.assertEqual(
			one_question.without_narration(
				"Exactly, report it to your manager first\nThat was the last idea."
			),
			"Exactly, report it to your manager first",
		)
		self.assertEqual(
			one_question.without_narration(
				"I'll tick that off.\nTwo steps:\n1. Tell HR\n2. Keep the evidence"
			),
			"Two steps:\n1. Tell HR\n2. Keep the evidence",
		)

	# Guards a quoted message cut at its own full stop: `."` ends the quote's sentence too.
	def test_a_quoted_message_reaches_the_learner_whole(self):
		quoted = (
			'Brannoc messages you: "Great work today, and how about dinner tonight, just us." What do you do?'
		)
		self.assertEqual(one_question.one_ask(quoted), quoted)
		self.assertEqual(self._check([quoted]), {})


class TestExerciseRules(IntegrationTestCase):
	"""What an exercise may say, and how a lesson mixes its exercises and ends on the learner's words."""

	def setUp(self):
		self.ctx = ToolContext(session_id="variety-test-session", agent="lms/Learning Tutor", user="Guest")
		frappe.cache.set_value(tools._agreed_key(self.ctx.session_id), 1)
		frappe.cache.delete_value(tools._reply_asked_key(self.ctx.session_id))
		tools.free_turn_moment(self.ctx.session_id)

	def tearDown(self):
		frappe.cache.delete_value(tools._agreed_key(self.ctx.session_id))
		frappe.cache.delete_value(tools._reply_asked_key(self.ctx.session_id))
		tools.free_turn_moment(self.ctx.session_id)

	# Guards an exercise that answers itself: "The Quality team checks this target at ___" for
	# "quality audits".
	def test_a_fill_whose_sentence_repeats_its_answer_is_sent_back(self):
		def fill(text, answers, prompt="Complete the rule"):
			return {"kind": "fill", "prompt": prompt, "text": text, "answers": answers}

		given_away = fill("The Quality team checks this target at ___.", ["quality audits"])
		self.assertTrue(tools._blank_given_away(given_away))
		self.assertIsNone(tools._blank_given_away(fill("A complaint goes to the ___.", ["IC"])))
		# A unit says nothing on its own: the blank asks for the number.
		self.assertIsNone(
			tools._blank_given_away(
				fill("Complain within ___, and a reply comes within 10 days.", ["90 days"])
			)
		)
		# A shared topic word alone gives nothing away.
		self.assertIsNone(
			tools._blank_given_away(
				fill("Tell the ___ about any data breach.", ["data protection officer"], "Who hears of it?")
			)
		)

	# Guards a Group them item that points to a group by its name.
	def test_a_group_item_that_says_a_group_name_is_sent_back(self):
		def sort(buckets, text):
			return {
				"kind": "sort",
				"prompt": "Who handles it?",
				"buckets": buckets,
				"items": [{"text": text}],
			}

		owners = ["Top management", "Your functional owner"]
		self.assertTrue(tools._item_names_a_group(sort(owners, "Reporting on the ISMS to top management")))
		self.assertIsNone(tools._item_names_a_group(sort(owners, "Making sure ISMS roles are assigned")))
		# A one word name is too common to point anywhere.
		self.assertIsNone(tools._item_names_a_group(sort(["Yes", "No"], "No one else saw the message")))

	# Guards a chat that reads as a list of lines: it has the learner's own side, and a first time.
	def test_a_chat_goes_both_ways_and_starts_with_a_time(self):
		def chat(*segments):
			return {
				"kind": "spot",
				"idea": 0,
				"prompt": "Tap it.",
				"sender": "A colleague",
				"segments": segments,
			}

		first = {"text": "Release notes are ready.", "is_issue": False, "time": "Mon 10:12 AM"}
		mine = {"text": "Thanks, reading now.", "is_issue": False, "from_you": True}
		issue = {"text": "That blue top suits you.", "is_issue": True}
		self.assertIsNone(tools._reply_out_of_place(chat(first, mine, issue, mine)))
		self.assertIn("from_you", tools._reply_out_of_place(chat(first, issue)))
		self.assertIn("time", tools._reply_out_of_place(chat({**first, "time": None}, mine, issue, mine)))
		self.assertTrue(tools._reply_out_of_place(chat(first, mine, {**issue, "from_you": True}, mine)))
		# A scene is not a chat: no replies, no times asked for.
		scene = {"kind": "spot", "idea": 0, "prompt": "Tap the risks.", "segments": [issue]}
		self.assertIsNone(tools._reply_out_of_place(scene))
		self.assertTrue(tools._reply_out_of_place({**scene, "segments": [issue, mine]}))

	def test_an_exercise_with_the_learners_name_is_sent_back(self):
		reply = {"kind": "reply", "idea": 5, "prompt": "What do you say to Jannat in this moment?"}
		names = {"Flow Session": "learner@example.com", "User": "Jannat"}
		with patch.object(frappe.db, "get_value", side_effect=lambda doctype, *a, **k: names[doctype]):
			self.assertIn("Jannat is the learner", tools._learner_named("S1", reply))
			# After a full stop a name like Mark is a plain word; a month outside the question is not the learner.
			names["User"] = "Mark"
			self.assertIsNone(tools._learner_named("S1", {**reply, "prompt": "Mark the email as phishing."}))
			names["User"] = "May"
			self.assertIsNone(tools._learner_named("S1", {**reply, "prompt": "What is due on 31 May?"}))
			# Sign-up can keep the whole name in first_name.
			names["User"] = "Jannat Patel"
			self.assertIn("Jannat is the learner", tools._learner_named("S1", reply))

	# Guards a POSH lesson of five choose exercises in a row, and of four "Your call" among nine.
	def test_a_kind_comes_at_most_twice_in_a_row_and_in_a_lesson(self):
		in_a_row = [{"kind": "spot"}, {"kind": "choose"}, {"kind": "choose"}]
		with patch.object(tools, "_answered_moments", return_value=in_a_row):
			self.assertTrue(tools._kind_repeated(self.ctx.session_id, {"kind": "choose"}))
			self.assertIsNone(tools._kind_repeated(self.ctx.session_id, {"kind": "order"}))
		with patch.object(tools, "_answered_moments", return_value=in_a_row[:2]):
			self.assertIsNone(tools._kind_repeated(self.ctx.session_id, {"kind": "choose"}))
		answered = [{"kind": "choose"}, {"kind": "match"}, {"kind": "bet"}, {"kind": "fill"}]
		with patch.object(tools, "_answered_moments", return_value=answered):
			self.assertIn("sort", tools._kind_repeated(self.ctx.session_id, {"kind": "choose"}))
			self.assertIsNone(tools._kind_repeated(self.ctx.session_id, {"kind": "sort"}))

	# Guards Lumi teaching the last idea again, and testing it at once, when it only forgot to
	# confirm an exercise the learner got right.
	def test_finishing_confirms_an_idea_whose_last_exercise_was_right(self):
		answers = [{"idea": 5, "correct": False}, {"idea": 5, "correct": True}, {"idea": 6, "correct": False}]
		with patch.object(tools, "confirm") as confirm:
			tools._confirm_answered("evidence-x", [{"idea": 5}, {"idea": 6}], answers)
		confirm.assert_called_once_with("evidence-x", 5, False)

	def _finish(self, answers: list[dict], missing: list[dict] | None = None) -> str:
		with (
			patch.object(tools, "_learner_turns", return_value=10),
			patch.object(tools, "_teaching_evidence", return_value="evidence-x"),
			patch.object(tools, "_answered_moments", return_value=answers),
			patch.object(tools, "unconfirmed", return_value=missing or []),
			patch.object(tools, "confirm"),
			patch.object(course_learning, "finish_teaching") as finish,
		):
			reply = tools.finish_teaching.func("Knew it; taught the rest.", ctx=self.ctx)
		self.finished = finish.called
		return reply

	def test_a_lesson_with_exercises_ends_only_after_a_reply_in_their_own_words(self):
		self.assertIn("reply moment", self._finish([{"kind": "choose", "idea": 0, "correct": True}]))
		self.assertFalse(self.finished)
		# Asked once: a learner who said no to more exercises still finishes.
		self._finish([{"kind": "choose", "idea": 0, "correct": True}])
		self.assertTrue(self.finished)
		self._finish([{"kind": "reply", "idea": 0, "correct": None}])
		self.assertTrue(self.finished)
		# A learner who never agreed to exercises is not held back by it.
		self._finish([])
		self.assertTrue(self.finished)

	def test_an_unchecked_idea_is_checked_with_no_new_teaching(self):
		reply = self._finish([], missing=[{"idea": 6, "heading": "The timeline"}])
		self.assertIn("never teach", reply)
		self.assertFalse(self.finished)
