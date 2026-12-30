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

	def test_every_part_gets_its_best_passage_before_any_gets_a_second(self):
		from lms.lms.ai import course_plan, tools

		course = frappe._dict(
			knowledge_base="kb",
			ai_goal="Limit access to people who need it. Report a breach at once. Know the consequences of breaking the law.",
		)

		def search(kb, part):
			# Passages of one length, each naming its part's first word.
			return [
				{
					"source": f"{part.split()[0][:6]:<6} · p.{rank}",
					"content": f"{part[:6]} {rank} " + "x" * 80,
				}
				for rank in (1, 2)
			]

		with (
			patch.object(tools, "_search", side_effect=search),
			patch.object(course_plan, "GOAL_PASSAGES_LIMIT", 360),
		):
			text = "\n".join(course_plan.goal_passages(course, ""))
		# The limit fits three passages: the first of each part, the last part's too.
		self.assertIn("[Part 3, Know   · p.1]", text)
		self.assertNotIn("p.2]", text)

	def test_the_request_is_numbered_for_the_drafter(self):
		from lms.lms.ai import course_plan

		lines = course_plan.request_part_lines(
			"Report a breach at once. Know the consequences of breaking the law."
		)
		self.assertIn("2. Know the consequences of breaking the law.", lines)


class TestRequestCovered(IntegrationTestCase):
	"""A plan covers every part of the admin's request with a key idea, or says the material has
	nothing on it, and only after searching for it in other words."""

	GOAL = "Report a breach at once. Know the consequences of breaking the law."

	def _check(self, parts):
		from types import SimpleNamespace

		from lms.lms.ai import tools

		lesson = SimpleNamespace(
			activity_type="Lesson", points=[SimpleNamespace(heading="Report a suspected breach at once")]
		)
		plan = SimpleNamespace(parts=[tools.RequestPart(**part) for part in parts])
		with patch.object(frappe.db, "get_value", return_value=self.GOAL):
			return tools._request_not_covered("course", "S1", plan, [lesson])

	def test_a_part_left_out_is_sent_back(self):
		refusal = self._check([{"part": 1, "key_idea": "Report a suspected breach at once"}])
		self.assertIn("leave out part 2", refusal)

	def test_a_key_idea_the_plan_does_not_have_is_sent_back(self):
		refusal = self._check(
			[
				{"part": 1, "key_idea": "Report a suspected breach at once"},
				{"part": 2, "key_idea": "What breaking the rules costs"},
			]
		)
		self.assertIn("which the plan does not have", refusal)

	def test_a_part_not_in_the_material_must_be_searched_for_in_other_words(self):
		from lms.lms.ai import tools

		parts = [
			{"part": 1, "key_idea": " report a suspected  breach at once "},
			{"part": 2, "searched": ["fines", "penalties"]},
		]
		frappe.cache.delete_value(tools._searches_key("S1"))
		# Words it says it searched for but never did count for nothing.
		self.assertIn("such as fines and penalties for consequences", self._check(parts))

		tools._note_search("S1", "GDPR fines")
		tools._note_search("S1", "penalties for a breach")
		self.assertIsNone(self._check(parts))
		frappe.cache.delete_value(tools._searches_key("S1"))

	def test_the_admin_learns_what_the_material_is_missing(self):
		from lms.lms.ai import course_plan

		self.assertEqual(
			course_plan.uncovered_parts(
				self.GOAL,
				[{"part": 1, "key_idea": "Report"}, {"part": 2, "key_idea": "", "searched": ["fines"]}],
			),
			["Know the consequences of breaking the law."],
		)
