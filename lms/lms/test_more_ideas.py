from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.ai import course_learning, more_ideas
from lms.lms.ai.tools import MAX_KEY_IDEAS, LessonActivity


def _ideas(count: int) -> list[dict]:
	return [{"heading": f"Idea {i}", "body": "Text."} for i in range(count)]


class TestMoreKeyIdeas(IntegrationTestCase):
	"""An author asks Lumi for key ideas a lesson does not have yet, and edits them before saving."""

	def test_a_full_lesson_gets_no_more(self):
		with (
			patch.object(more_ideas.learner, "lesson_kind", return_value="lumi"),
			patch.object(frappe.db, "get_value", return_value="course"),
			patch.object(frappe, "get_doc", return_value=frappe._dict(name="course")),
		):
			with self.assertRaises(frappe.ValidationError):
				more_ideas.suggest("L1", _ideas(MAX_KEY_IDEAS))

	def test_only_a_lesson_with_lumi_has_key_ideas(self):
		with patch.object(more_ideas.learner, "lesson_kind", return_value="roleplay"):
			with self.assertRaises(frappe.ValidationError):
				more_ideas.suggest("L1", _ideas(3))

	def test_offered_ideas_come_back_cleaned_and_capped(self):
		ideas = [{"heading": "  Appeal a decision ", "body": " Within 90 days. "}, {"heading": " "}]
		more_ideas.offer("course", "S-offer", ideas + _ideas(MAX_KEY_IDEAS))
		state = more_ideas.state("S-offer")
		self.assertFalse(state["running"])
		self.assertEqual(
			state["ideas"][0], {"heading": "Appeal a decision", "body": "Within 90 days.", "source": ""}
		)
		self.assertEqual(len(state["ideas"]), MAX_KEY_IDEAS)

	def test_a_lesson_holds_at_most_twelve_key_ideas(self):
		with patch.object(course_learning.learner, "lesson_kind", return_value="lumi"):
			with self.assertRaises(frappe.ValidationError):
				course_learning.save_lesson_block("L1", None, {"points": _ideas(MAX_KEY_IDEAS + 1)})

	def test_the_drafter_writes_three_to_twelve_key_ideas(self):
		lesson = {"activity_type": "Lesson", "title": "T", "summary": "S", "minutes": 5}
		LessonActivity(**lesson, points=_ideas(MAX_KEY_IDEAS))
		with self.assertRaises(ValueError):
			LessonActivity(**lesson, points=_ideas(MAX_KEY_IDEAS + 1))

	def test_a_question_bank_holds_twenty_five_or_two_for_every_key_idea(self):
		from lms.lms.ai.tools import question_bank_size

		self.assertEqual(question_bank_size(10), 25)
		self.assertEqual(question_bank_size(MAX_KEY_IDEAS), 25)
		self.assertEqual(question_bank_size(13), 26)


class TestGoalPassages(IntegrationTestCase):
	"""Each part of the admin's goal brings the material's best passages on it to the plan."""

	def test_each_part_of_the_goal_brings_its_passages(self):
		from lms.lms.ai import course_plan, tools

		course = frappe._dict(
			knowledge_base="kb",
			ai_goal="Keep access need-to-know. Keep data only as long as the ROPA says. Ask consent.",
		)
		found = {
			"Keep access need-to-know.": [
				{"source": "Policy · p.13", "content": "Access on a need-to-know basis."}
			],
			"Keep data only as long as the ROPA says.": [
				{
					"source": "Policy · p.11",
					"content": "The ROPA sets the retention period for each activity.",
				}
			],
		}
		with patch.object(tools, "_search", side_effect=lambda kb, part: found.get(part, [])) as search:
			lines = course_plan.goal_passages(course, "[Policy · p.13]\nAccess on a need-to-know basis.")
		# "Ask consent." is too short to search on its own.
		self.assertEqual(search.call_count, 2)
		text = "\n".join(lines)
		self.assertIn("The ROPA sets the retention period", text)
		# A passage the sample already has is not sent twice.
		self.assertNotIn("Policy · p.13", text)

	def test_a_search_that_fails_never_stops_the_plan(self):
		from lms.lms.ai import course_plan, tools

		course = frappe._dict(knowledge_base="kb", ai_goal="Keep data only as long as the ROPA says.")
		with (
			patch.object(tools, "_search", side_effect=RuntimeError("embedder down")),
			patch.object(frappe, "log_error"),
		):
			self.assertEqual(course_plan.goal_passages(course, ""), [])
