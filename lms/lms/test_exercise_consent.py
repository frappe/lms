import frappe
from frappe.flow.lib.tool import ToolContext
from frappe.tests import IntegrationTestCase

from lms.lms.ai import tools


class TestExerciseConsent(IntegrationTestCase):
	"""Lumi shows no exercise until the learner has said yes to trying some."""

	def setUp(self):
		self.ctx = ToolContext(session_id="consent-test-session", agent="lms/Learning Tutor", user="Guest")
		frappe.cache.delete_value(tools._agreed_key(self.ctx.session_id))
		tools.free_turn_moment(self.ctx.session_id)

	def _show(self) -> str:
		return tools.show_moment.func({"kind": "choose"}, ctx=self.ctx)

	def test_an_exercise_waits_for_the_learners_yes(self):
		self.assertTrue(self._show().startswith(tools.NOT_SHOWN))
		tools.begin_exercises.func(ctx=self.ctx)
		self.assertFalse(self._show().startswith(tools.NOT_SHOWN))

	# Guards the next course asking about their job again: the yes is where Lumi hands over what
	# they said about their work, and it is kept on the enrollment of this lesson.
	def test_the_yes_keeps_what_they_said_about_their_work(self):
		from unittest.mock import patch

		from lms.lms.ai import about_learner, learner

		lesson = frappe._dict(evidence="evidence-x")
		with (
			patch.object(learner, "for_session", return_value=lesson),
			patch.object(learner, "situations_record", return_value=frappe._dict(name="enrollment-x")),
			patch.object(about_learner, "remember") as remember,
		):
			tools.begin_exercises.func(about_them="Builds the product, in calls most days.", ctx=self.ctx)
		remember.assert_called_once_with("enrollment-x", "Builds the product, in calls most days.")

		# A failure to keep it leaves the yes standing: the first exercise still shows.
		frappe.cache.delete_value(tools._agreed_key(self.ctx.session_id))
		with (
			patch.object(learner, "for_session", side_effect=frappe.DoesNotExistError),
			patch.object(frappe, "log_error") as logged,
		):
			answer = tools.begin_exercises.func(about_them="Runs the night shift.", ctx=self.ctx)
		self.assertTrue(answer.startswith("Noted."))
		logged.assert_called_once()
		self.assertFalse(self._show().startswith(tools.NOT_SHOWN))

	def test_an_option_that_gives_the_answer_away_is_sent_back(self):
		tools.begin_exercises.func(ctx=self.ctx)
		options = [
			{"text": "Answer from memory.", "correct": False, "why": "It may be wrong."},
			{
				"text": "Open the Quality Manual on the shared drive and check the policy before you answer.",
				"correct": True,
				"why": "It is the source.",
			},
		]
		moment = {"kind": "choose", "idea": 0, "prompt": "What do you do?", "options": options}
		self.assertTrue(self._show_moment(moment).startswith(tools.NOT_SHOWN))
		options[0]["text"] = "Answer from memory, then check the wording with your manager later."
		self.assertFalse(self._show_moment(moment).startswith(tools.NOT_SHOWN))

	def _show_moment(self, moment: dict) -> str:
		return tools.show_moment.func(moment, ctx=self.ctx)
