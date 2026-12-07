import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.ai import conversation, course_plan


class TestKeyIdeas(IntegrationTestCase):
	"""The author sets how many key ideas the lesson covers; 7 unless they change it."""

	def test_the_count_defaults_to_seven_and_stays_in_range(self):
		goal = frappe._dict(key_ideas=None)
		self.assertEqual(course_plan.key_idea_count(goal), 7)
		goal.key_ideas = 10
		self.assertEqual(course_plan.key_idea_count(goal), 10)
		goal.key_ideas = 40
		self.assertEqual(course_plan.key_idea_count(goal), 12)
		goal.key_ideas = 1
		self.assertEqual(course_plan.key_idea_count(goal), 3)

	def test_the_lesson_brief_lists_what_the_practice_tests(self):
		roleplays = [
			{
				"learner_task": "Show the auditor your records",
				"rubric": [{"criterion": "Corrective action", "good": "Names the 45-day plan"}],
			}
		]
		questions = [{"question": "Where is the manual?", "options": ["Drive", "Desk"], "answer_index": 0}]
		self.assertEqual(
			conversation.practice_tests(roleplays, questions),
			{
				"role_plays": [
					{
						"task": "Show the auditor your records",
						"graded_on": ["Corrective action: Names the 45-day plan"],
					}
				],
				# The answer stays out: the brief sits in the learner's own session.
				"check_questions": ["Where is the manual?"],
			},
		)
