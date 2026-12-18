import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.ai import conversation


class TestKeyIdeas(IntegrationTestCase):
	"""What a lesson with Lumi's key ideas brief carries."""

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
