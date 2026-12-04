# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.cache_manager import clear_defaults_cache

from lms.lms import telemetry
from lms.lms.test_helpers import BaseTestUtils


class TestAITelemetry(BaseTestUtils):
	"""Product events for courses built with AI: counts and kinds, and only for real learners."""

	def setUp(self):
		super().setUp()
		clear_defaults_cache("__default")
		capture = patch("lms.lms.telemetry.capture")
		self.capture = capture.start()
		self.addCleanup(capture.stop)
		enabled = patch("lms.lms.telemetry.pulse_enabled", return_value=True)
		enabled.start()
		self.addCleanup(enabled.stop)
		self.instructor = self._create_user(
			"ai-telemetry-instructor@example.com", "AI", "Instructor", ["Course Creator"]
		)

	def _sent(self, event: str) -> list[dict]:
		return [c.kwargs["properties"] for c in self.capture.call_args_list if c.args[0] == event]

	def test_a_course_says_whether_it_was_built_with_ai(self):
		course = frappe.get_doc(
			{
				"doctype": "LMS Course",
				"title": f"AI Telemetry {frappe.generate_hash(length=6)}",
				"short_introduction": "For telemetry",
				"description": "For telemetry",
				"built_with_ai": 1,
				"instructors": [{"instructor": self.instructor.name}],
			}
		).insert()
		self.assertTrue(self._sent("course_created")[0]["built_with_ai"])
		course.published = 1
		course.save()
		self.assertTrue(self._sent("course_published")[0]["built_with_ai"])

	def test_connecting_ai_names_where_it_was_connected_from(self):
		telemetry.ai_connected("gemini", False, "make_it_mine")
		telemetry.ai_connected("openai", True, "somewhere-else")
		sent = self._sent("ai_connected")
		self.assertEqual(
			[(e["provider"], e["source"], e["embedding_only"]) for e in sent],
			[("gemini", "make_it_mine", False), ("openai", "other", True)],
		)

	def test_a_learners_lesson_is_reported_but_not_an_authors_student_view(self):
		evidence = frappe._dict(kind="roleplay", passed=1)
		learner = frappe._dict(course="some-course", member_type="Student")
		author = frappe._dict(course="some-course", member_type="Staff")
		telemetry.ai_lesson_finished(learner, evidence, score=80, points=4, points_covered=4)
		telemetry.ai_lesson_finished(author, evidence, score=80, points=4, points_covered=4)
		self.assertEqual(
			self._sent("ai_lesson_finished"),
			[{"kind": "roleplay", "passed": True, "score": 80, "points": 4, "points_covered": 4}],
		)

	def test_the_example_courses_pretend_learners_are_not_reported(self):
		with patch.object(telemetry, "demo_course", return_value="example-course"):
			telemetry.ai_course_passed(frappe._dict(course="example-course", member_type="Student"), 90)
			telemetry.ai_course_passed(frappe._dict(course="real-course", member_type="Student"), 90)
		self.assertEqual(self._sent("ai_course_passed"), [{"score": 90}])
