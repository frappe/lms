import json
from unittest.mock import patch

import frappe
from frappe.flow.lib.tool import ToolContext
from frappe.tests import IntegrationTestCase

from lms.lms.ai import conversation, tools


def _row(role: str, content: str | None = None, tool_calls=None, tool_call_id=None) -> dict:
	return frappe._dict(
		role=role,
		content=content,
		tool_calls=json.dumps(tool_calls) if tool_calls else None,
		tool_call_id=tool_call_id,
	)


def _shown_exercise(call_id: str, result: str = "Shown to the learner. Your turn is over.") -> list[dict]:
	return [
		_row("assistant", None, [{"id": call_id, "name": "lms__show_moment", "arguments": {}}]),
		_row("tool", result, tool_call_id=call_id),
	]


class TestOneExercisePerTurn(IntegrationTestCase):
	"""A turn puts one exercise in front of the learner; a second one would replace it unanswered."""

	def setUp(self):
		self.ctx = ToolContext(session_id="turn-test-session", agent="lms/Learning Tutor", user="Guest")
		frappe.cache.set_value(tools._agreed_key(self.ctx.session_id), 1)
		tools.free_turn_moment(self.ctx.session_id)

	def tearDown(self):
		frappe.cache.delete_value(tools._agreed_key(self.ctx.session_id))
		tools.free_turn_moment(self.ctx.session_id)

	def _show(self) -> str:
		return tools.show_moment.func({"kind": "spot"}, ctx=self.ctx)

	def test_a_second_exercise_in_the_same_turn_is_refused(self):
		self.assertFalse(self._show().startswith(tools.NOT_SHOWN))
		second = self._show()
		self.assertTrue(second.startswith(tools.NOT_SHOWN))
		self.assertIn("already on screen", second)

	def test_the_learners_next_message_frees_the_turn(self):
		self._show()
		tools.free_turn_moment(self.ctx.session_id)
		self.assertFalse(self._show().startswith(tools.NOT_SHOWN))

	def test_an_exercise_sent_back_for_a_fix_does_not_use_up_the_turn(self):
		giveaway = {
			"kind": "choose",
			"options": [
				{"text": "Guess.", "correct": False},
				{"text": "Check the written procedure before you change anything at all.", "correct": True},
			],
		}
		self.assertTrue(tools.show_moment.func(giveaway, ctx=self.ctx).startswith(tools.NOT_SHOWN))
		self.assertFalse(self._show().startswith(tools.NOT_SHOWN))


class TestStalledTurn(IntegrationTestCase):
	"""A lesson turn that leaves the learner nothing to answer is caught, and only that turn."""

	def test_a_turn_that_ends_on_a_statement_has_stalled(self):
		rows = [
			_row("user", "BRIEF {}"),
			_row("assistant", "Where does quality show up in your work?"),
			_row("user", 'MOMENT_RESULT {"id": "m4"}'),
			_row("assistant", "You got the first two steps down. Verifying comes last."),
		]
		self.assertTrue(conversation.turn_stalled(rows, {}))

	def test_a_question_or_a_shown_exercise_settles_the_turn(self):
		asked = [_row("user", "hi"), _row("assistant", "Good. Ready for an exercise?")]
		self.assertFalse(conversation.turn_stalled(asked, {}))
		showed = [_row("user", "yes"), _row("assistant", "Spot on."), *_shown_exercise("m1")]
		self.assertFalse(conversation.turn_stalled(showed, {}))

	def test_a_refused_exercise_does_not_settle_the_turn(self):
		rows = [
			_row("user", "yes"),
			_row("assistant", "Here it comes."),
			*_shown_exercise("m1", tools.NOT_SHOWN + "An exercise is already on screen."),
		]
		self.assertTrue(conversation.turn_stalled(rows, {}))

	# Guards a lesson that skipped "are you ready": a call that failed on its arguments never reached
	# the learner, so it neither settles the turn nor counts as an exercise already shown.
	def test_an_exercise_call_that_failed_counts_as_not_shown(self):
		failed = "1 validation error for show_moment\nidea\n  Unexpected keyword argument"
		rows = [_row("user", "yes"), _row("assistant", "Here it comes."), *_shown_exercise("m1", failed)]
		self.assertTrue(conversation.turn_stalled(rows, {}))
		self.assertFalse(tools.exercise_shown(failed))
		self.assertFalse(tools.exercise_shown(tools.NOT_SHOWN + "Ask first."))
		self.assertTrue(tools.exercise_shown(tools._shown()))

	def test_a_question_the_check_cut_still_counts(self):
		text = "Good. What do you do first, and who do you tell?"
		rows = [_row("user", "ok"), _row("assistant", text)]
		self.assertFalse(conversation.turn_stalled(rows, {text: "Good. What do you do first?"}))

	def test_the_turn_after_a_nudge_never_asks_for_another(self):
		rows = [
			_row("user", "MOMENT_RESULT {}"),
			_row("assistant", "That's the order."),
			_row("user", conversation.KEEP_GOING + conversation.SYSTEM_NOTE + conversation.KEEP_GOING_NOTE),
			_row("assistant", "And that wraps it up."),
		]
		self.assertFalse(conversation.turn_stalled(rows, {}))


class TestRolePlayPoints(IntegrationTestCase):
	"""The points a role-play's learner has covered, as the character marks them."""

	def setUp(self):
		self.session = "points-test-session"
		frappe.cache.delete_value(conversation._points_key(self.session))

	def tearDown(self):
		frappe.cache.delete_value(conversation._points_key(self.session))

	def test_points_add_up_once_each_in_order(self):
		conversation.cover_point(self.session, "Guest", 2)
		conversation.cover_point(self.session, "Guest", 0)
		self.assertEqual(conversation.cover_point(self.session, "Guest", 2), [0, 2])
		self.assertEqual(conversation.covered_points(self.session), [0, 2])

	def test_only_the_learner_who_owns_the_session_can_read_them(self):
		with self.assertRaises(frappe.PermissionError):
			conversation.roleplay_points(self.session)


class TestTranscriptionHint(IntegrationTestCase):
	"""Whisper is told the names the material uses, so it writes them right."""

	def test_the_names_the_material_uses_come_first(self):
		names = conversation.proper_names(
			[
				"Your part in the Frappe QMS. The Quality Manual FRA-QM-01 is kept on Frappe's drive.",
				"QMS audits: every team at Frappe reports incidents to the Quality Team.",
			]
		)
		self.assertEqual(names[:2], ["Frappe", "QMS"])
		self.assertIn("FRA-QM-01", names)
		self.assertNotIn("Your", names)
		self.assertNotIn("The", names)


class TestRolePlayEnding(IntegrationTestCase):
	"""A role-play with points to cover goes on until they are covered, and always ends."""

	content = {"exchanges": 4, "rubric": [{"criterion": "Records it"}, {"criterion": "Plans the fix"}]}

	def test_points_double_the_replies_it_can_take(self):
		self.assertEqual(conversation.roleplay_reply_cap(self.content), 8)
		self.assertEqual(conversation.roleplay_reply_cap({"exchanges": 8, "rubric": [{}]}), 12)
		self.assertEqual(conversation.roleplay_reply_cap({"exchanges": 4}), 4)

	def test_each_reply_names_the_points_still_open(self):
		note = conversation.points_note(self.content, [0])
		self.assertIn("1. Plans the fix", note)
		self.assertNotIn("Records it", note)
		self.assertEqual(conversation.points_note(self.content, [0, 1]), conversation.ALL_COVERED_NOTE)
		self.assertEqual(conversation.points_note({"exchanges": 4}, []), "")


class TestOneIdeaPerReply(IntegrationTestCase):
	"""A reply that asks Lumi to tick everything off confirms one idea at most."""

	def setUp(self):
		self.ctx = ToolContext(session_id="confirm-test-session", agent="lms/Learning Tutor", user="Guest")
		frappe.cache.delete_value(tools._confirmed_key(self.ctx.session_id))
		self.addCleanup(frappe.cache.delete_value, tools._confirmed_key(self.ctx.session_id))

	def _confirm(self, idea: int, turn: int) -> str:
		with (
			patch.object(tools, "_teaching_evidence", return_value="evidence"),
			patch.object(tools, "_learner_turns", return_value=turn),
			patch("lms.lms.ai.ideas.confirm", return_value=[1, 2]) as confirm,
		):
			reply = tools.confirm_idea.func(idea=idea, needed_teaching=False, ctx=self.ctx)
		return reply, confirm.called

	def test_a_second_idea_on_the_same_reply_is_refused(self):
		_reply, confirmed = self._confirm(0, turn=3)
		self.assertTrue(confirmed)
		reply, confirmed = self._confirm(1, turn=3)
		self.assertFalse(confirmed)
		self.assertTrue(reply.startswith("Not confirmed"))

	def test_the_next_reply_can_confirm_the_next_idea(self):
		self._confirm(0, turn=3)
		_reply, confirmed = self._confirm(1, turn=4)
		self.assertTrue(confirmed)

	# Guards a run through a finished lesson that went quiet: the turn left nothing to answer, and
	# the page never nudged Lumi, because every finished lesson counted as over.
	def test_a_finished_lesson_gone_through_again_is_nudged_while_ideas_are_left(self):
		from lms.lms.ai import ideas

		finished = frappe._dict(status="Graded", evidence="evidence-x")
		quiet = [
			{"role": "user", "content": "I see.", "tool_calls": None, "tool_call_id": None},
			{
				"role": "assistant",
				"content": "Good, that is the rule.",
				"tool_calls": None,
				"tool_call_id": None,
			},
		]
		with (
			patch.object(conversation.learner, "for_session", return_value=finished),
			patch.object(conversation.frappe, "get_all", return_value=quiet),
			patch.object(ideas, "unconfirmed", return_value=[{"idea": 2}]) as left,
		):
			self.assertTrue(conversation._stalled("session-x", {}))
			left.return_value = []
			self.assertFalse(conversation._stalled("session-x", {}))


class TestExerciseVariety(IntegrationTestCase):
	"""A lesson mixes its exercises and ends on the learner's own words, not a run of one kind."""

	def setUp(self):
		self.ctx = ToolContext(session_id="variety-test-session", agent="lms/Learning Tutor", user="Guest")
		frappe.cache.set_value(tools._agreed_key(self.ctx.session_id), 1)
		frappe.cache.delete_value(tools._reply_asked_key(self.ctx.session_id))
		tools.free_turn_moment(self.ctx.session_id)

	def tearDown(self):
		frappe.cache.delete_value(tools._agreed_key(self.ctx.session_id))
		frappe.cache.delete_value(tools._reply_asked_key(self.ctx.session_id))
		tools.free_turn_moment(self.ctx.session_id)

	# Guards a POSH lesson of five choose exercises in a row (14 Dec 2026).
	def test_a_third_exercise_of_one_kind_in_a_row_is_sent_back(self):
		answered = [{"kind": "spot"}, {"kind": "choose"}, {"kind": "choose"}]
		with patch.object(tools, "_answered_moments", return_value=answered):
			self.assertTrue(tools._kind_repeated(self.ctx.session_id, {"kind": "choose"}))
			self.assertIsNone(tools._kind_repeated(self.ctx.session_id, {"kind": "order"}))
		with patch.object(tools, "_answered_moments", return_value=answered[:2]):
			self.assertIsNone(tools._kind_repeated(self.ctx.session_id, {"kind": "choose"}))

	# Guards a POSH lesson of four "Your call" exercises among nine, and no sort (17 Dec 2026).
	def test_a_kind_comes_at_most_twice_a_lesson(self):
		answered = [{"kind": "choose"}, {"kind": "match"}, {"kind": "bet"}, {"kind": "fill"}]
		with patch.object(tools, "_answered_moments", return_value=answered):
			refusal = tools._kind_repeated(self.ctx.session_id, {"kind": "choose"})
			self.assertIn("sort", refusal)
			self.assertNotIn("match", refusal.split(":")[-1])
			self.assertIsNone(tools._kind_repeated(self.ctx.session_id, {"kind": "sort"}))
			self.assertIsNone(tools._kind_repeated(self.ctx.session_id, {"kind": "match"}))

	# Guards Lumi teaching the last idea again, and testing it at once, when it only forgot to
	# confirm an exercise the learner got right.
	def test_finishing_confirms_an_idea_whose_last_exercise_was_right(self):
		from lms.lms.ai import ideas

		answers = [{"idea": 5, "correct": False}, {"idea": 5, "correct": True}, {"idea": 6, "correct": False}]
		with patch.object(ideas, "confirm") as confirm:
			tools._confirm_answered("evidence-x", [{"idea": 5}, {"idea": 6}], answers)
		confirm.assert_called_once_with("evidence-x", 5, False)

	def _finish(self, answers: list[dict], missing: list[dict] | None = None) -> str:
		from lms.lms.ai import course_learning, ideas

		with (
			patch.object(tools, "_learner_turns", return_value=10),
			patch.object(tools, "_teaching_evidence", return_value="evidence-x"),
			patch.object(tools, "_answered_moments", return_value=answers),
			patch.object(ideas, "unconfirmed", return_value=missing or []),
			patch.object(ideas, "confirm"),
			patch.object(course_learning, "finish_teaching") as finish,
		):
			reply = tools.finish_teaching.func("Knew it; taught the rest.", ctx=self.ctx)
		self.finished = finish.called
		return reply

	def test_a_lesson_with_exercises_ends_only_after_a_reply_in_their_own_words(self):
		reply = self._finish([{"kind": "choose", "idea": 0, "correct": True}])
		self.assertIn("reply moment", reply)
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
		self.assertIn("one question", reply)
		self.assertFalse(self.finished)
