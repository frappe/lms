from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.ai import conversation, one_question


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
		self.assertFalse(one_question.asks(shown))
		sent = one_question.with_what_they_saw("one-q-session", "ok")
		self.assertIn("By when must that member pass it to the IC?", sent)
		self.assertIn("later", sent)

		# Told in one message, asked in the next of the same turn.
		first = "Once the inquiry is complete, the IC has 5 days to send the report to everyone."
		second = "If the inquiry finishes on 1 June, by what date must the report reach all parties?"
		self.assertEqual(self._check([first, second], teaching=True), {second: ""})

		# A role-play character may ask what it likes.
		self.assertEqual(self._check([told]), {})

	def test_a_lesson_question_on_something_not_told_stays(self):
		confirmed = (
			"Nailed it, 3 months is right to file the complaint. How long does the respondent have to reply?"
		)
		self.assertEqual(self._check([confirmed], teaching=True), {})
		other = "The report goes out within 5 days. How long does the respondent have to reply?"
		self.assertEqual(self._check([other], teaching=True), {})
		self.assertEqual(self._check(["How long does the IC have to finish an inquiry?"], teaching=True), {})
		# One shared word is not the same deadline, and a duration in a scenario tells nothing.
		for reply in (
			"The complaint must be filed within 3 months. How long does the IC have to finish the inquiry into the complaint?",
			"If she filed it a week ago, how many days does she have left?",
			"One day a colleague reports harassment to you. By when must the report reach the IC?",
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

	def test_the_tutor_hears_of_a_cut_question_and_a_shortened_reply_together(self):
		first = (
			"The IC has 5 days to send the report once the inquiry ends. "
			"By what date must the report go out if the inquiry ends on 1 June?"
		)
		self._check([first, "And who receives it?"], teaching=True)
		sent = one_question.with_what_they_saw("one-q-session", "ok")
		self.assertIn("was not shown", sent)
		self.assertIn("shortened", sent)

	def test_only_the_first_ask_is_kept(self):
		self.assertEqual(
			one_question.one_ask("Fine. So which system did you log it in, and what is the reference?"),
			"Fine. So which system did you log it in?",
		)
		self.assertEqual(
			one_question.one_ask("What is the ticket number? And what date was it logged?"),
			"What is the ticket number?",
		)
		either_or = "Do you fix it yourself, or does someone else decide?"
		self.assertEqual(one_question.one_ask(either_or), either_or)
		self.assertEqual(
			one_question.one_ask(
				"How long does the IC have to finish, and after that how many days for the report?"
			),
			"How long does the IC have to finish?",
		)

	def test_a_turn_with_one_question_is_left_alone(self):
		self.assertEqual(self._check(["Good catch. Where would you look first?"]), {})
		self.assertEqual(self._check(["Where would you look first? Take your time."]), {})

	def test_a_joined_ask_is_cut(self):
		reply = "Fine. Which system did you log it in, and what is the reference?"
		self.assertEqual(self._check([reply]), {reply: "Fine. Which system did you log it in?"})

	def test_the_reply_stops_at_its_first_question(self):
		reply = "Right. Where is it logged? Who signed it off?"
		self.assertEqual(self._check([reply]), {reply: "Right. Where is it logged?"})

	def test_a_second_message_in_the_turn_that_asks_again_is_dropped(self):
		first, second = "Good. Where did you log it?", "Noted. And who checked your fix?"
		self.assertEqual(self._check([first, second]), {second: ""})

	def test_a_later_message_that_only_tells_them_something_stays(self):
		told = "The policy gives three months from the last incident."
		self.assertEqual(self._check(["Good. Where did you log it?", told]), {})
		self.assertEqual(self._check(["Good instinct.", "A peer takes their place. Who is that?"]), {})

	# Guards two messages at once: the first asked without a question mark, a tool ran, and the
	# second asked something else.
	def test_an_ask_with_no_question_mark_is_the_turns_question(self):
		first = "Thanks for telling me, that's a useful place to start. I'd like to know how you handled it, or what you would want to do if it happened again."
		second = "Thanks for being open about that, it's a common moment to feel unsure. What was said in that meeting, in a sentence or two?"
		self.assertTrue(one_question.asks(first))
		self.assertEqual(self._check([first, second]), {second: ""})
		self.assertTrue(one_question.asks("Tell me what happened next."))
		self.assertFalse(one_question.asks("Thanks for telling me, that gives me a clear picture."))
		self.assertFalse(one_question.asks("I told them to let me know. Then the policy applies."))

		# A closing courtesy asks for nothing: the turn's real question still shows.
		courtesy = "Good, that covers it. Let me know if anything is unclear."
		self.assertFalse(one_question.asks(courtesy))
		self.assertEqual(self._check([courtesy, "Which message would you report first?"]), {})
		self.assertFalse(one_question.asks("Tell me if you get stuck."))
		self.assertTrue(one_question.asks("Thanks. Tell me what happened next."))

	def test_the_next_message_says_what_the_learner_saw(self):
		self._check(["Right. Where is it logged? Who signed it off?"])
		sent = one_question.with_what_they_saw("one-q-session", "In the Helpdesk.")
		self.assertTrue(sent.startswith("In the Helpdesk." + conversation.SYSTEM_NOTE))
		self.assertIn("Where is it logged?", sent)
		self.assertEqual(one_question.with_what_they_saw("one-q-session", "Next."), "Next.")

	def test_a_line_that_only_hands_an_exercise_over_is_dropped(self):
		# Lines from a real session (29 Nov 2026): the exercise already says what to do.
		for line in (
			"Here's the first one.",
			"I've put the exercise on screen for you.",
			"Over to you on the matching.",
			"The exercise is on your screen now.",
			"Take your time with that one, Ashley.",
		):
			self.assertEqual(one_question.without_narration(f"Good thinking. {line}"), "Good thinking.")
		teaching = (
			"Here's the one thing to remember: people ignore a request that is unclear, not one they dislike."
		)
		self.assertEqual(one_question.without_narration(teaching), teaching)
		self.assertEqual(one_question.without_narration("Your turn to try?"), "Your turn to try?")

	def test_a_sentence_that_only_announces_a_tool_call_is_dropped(self):
		self.assertEqual(
			one_question.without_narration("Good, you went straight to the deadline. I'll confirm that one."),
			"Good, you went straight to the deadline.",
		)
		self.assertEqual(one_question.without_narration("Right. I\u2019ll tick that off."), "Right.")
		self.assertEqual(
			one_question.without_narration("I will mark the assembly point idea done. What next?"),
			"What next?",
		)
		mentions = "So you can confirm you are reading the current one."
		self.assertEqual(one_question.without_narration(mentions), mentions)
		reply = "Spot on. I'll confirm that idea now."
		self.assertEqual(self._check([reply]), {reply: "Spot on."})
		teaching = "Let me mark the steps you got right before we look at the order of the rest."
		self.assertEqual(one_question.without_narration(teaching), teaching)
		self.assertEqual(
			one_question.without_narration("Let me confirm, is it Friday?"), "Let me confirm, is it Friday?"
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
		self.assertTrue(one_question.asks("Thanks for that. Tell me how you would log it on frappe.io."))

	# Guards the tutor reading out its own checklist to the learner. Only its checklist words are
	# dropped: "Only the timeline is left" is left to the prompt rule, since "Only two days are
	# left to report it" is teaching.
	def test_a_line_that_says_what_is_left_is_dropped(self):
		self.assertEqual(
			one_question.without_narration("Good, you have that one. That was the last idea."),
			"Good, you have that one.",
		)
		self.assertEqual(
			one_question.without_narration("Nice. Just one more idea to go. When does the clock start?"),
			"Nice. When does the clock start?",
		)
		teaching = "The forms that are left on the desk overnight go in the locked drawer."
		self.assertEqual(one_question.without_narration(teaching), teaching)
		self.assertEqual(one_question.without_narration("Which one is left?"), "Which one is left?")
		for rule in (
			"If any budget is left, return it to Finance.",
			"Keep the last one for your records.",
			"Good point. Only two days are left to report it.",
			"Keep the last piece of evidence safe.",
			"There are two things left to check: the date and the signature.",
			"Any travel costs still to cover are paid by the company.",
			"The last idea is that you report within 24 hours, in writing.",
			"Remember the last idea: report within 10 days.",
		):
			self.assertEqual(one_question.without_narration(rule), rule)

	# Guards a whole reply dropped with a progress line on its own line after it.
	def test_a_line_break_ends_a_sentence(self):
		self.assertEqual(
			one_question.without_narration(
				"Exactly, report it to your manager first\nThat was the last idea."
			),
			"Exactly, report it to your manager first",
		)

	# Guards a list after a dropped line run together into one line.
	def test_a_dropped_line_keeps_the_line_breaks_after_it(self):
		self.assertEqual(
			one_question.without_narration(
				"I'll tick that off.\nTwo steps:\n1. Tell HR\n2. Keep the evidence"
			),
			"Two steps:\n1. Tell HR\n2. Keep the evidence",
		)
		self.assertEqual(
			one_question.without_narration("Right. I'll confirm that now. Next, the deadline."),
			"Right. Next, the deadline.",
		)

	# Guards a quoted message cut at its own full stop: `."` ends the quote's sentence too.
	def test_a_quoted_message_reaches_the_learner_whole(self):
		quoted = (
			'Brannoc messages you: "Great work today, and how about dinner tonight, just us." What do you do?'
		)
		self.assertEqual(one_question.one_ask(quoted), quoted)
		self.assertEqual(self._check([quoted]), {})

	# Guards Lumi being told a question was cut when only "I'll confirm that now" was dropped.
	def test_the_tutor_hears_of_a_shortened_reply_only_when_a_question_was_cut(self):
		self._check(["Spot on, you caught both. I'll confirm that idea now."])
		self.assertEqual(one_question.with_what_they_saw("one-q-session", "ok"), "ok")
		self._check(["Which system did you log it in? And what is the reference?"])
		self.assertIn("shortened", one_question.with_what_they_saw("one-q-session", "ok"))
		# A joined ask cut to its first half keeps one question mark, and is still told.
		self._check(["What would you do, and why does it matter?"])
		self.assertIn("shortened", one_question.with_what_they_saw("one-q-session", "ok"))
