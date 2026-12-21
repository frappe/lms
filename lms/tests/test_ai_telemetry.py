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
		telemetry.ai_connected("gemini", "make_it_mine")
		telemetry.ai_connected("openai", "somewhere-else")
		sent = self._sent("ai_connected")
		self.assertEqual(
			[(e["provider"], e["source"]) for e in sent],
			[("gemini", "make_it_mine"), ("openai", "other")],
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

	def test_a_lesson_start_says_whether_the_learner_speaks_or_types(self):
		learner = frappe._dict(course="some-course", member_type="Student")
		telemetry.ai_lesson_started(learner, "lumi", mode="speak")
		telemetry.ai_lesson_started(learner, "roleplay", mode="unavailable", again=True)
		telemetry.ai_lesson_started(learner, "lumi", mode="shout")
		self.assertEqual(
			self._sent("ai_lesson_started"),
			[
				{"kind": "lumi", "mode": "speak", "again": False},
				{"kind": "roleplay", "mode": "unavailable", "again": True},
				{"kind": "lumi", "mode": "unknown", "again": False},
			],
		)

	def test_a_failed_reply_names_only_the_kind_of_error(self):
		telemetry.ai_reply_failed("lumi", frappe.PermissionError("not one of your lessons"))
		self.assertEqual(self._sent("ai_reply_failed"), [{"kind": "lumi", "error": "PermissionError"}])

	def test_a_helper_that_ended_is_reported_once_however_often_it_is_polled(self):
		session = f"telemetry-{frappe.generate_hash(length=8)}"
		telemetry.ai_helper_ended("goal", session, {"running": True})
		telemetry.ai_helper_ended("goal", session, {"running": False, "error": None}, options=3)
		telemetry.ai_helper_ended("goal", session, {"running": False, "error": None}, options=3)
		self.assertEqual(self._sent("ai_goal_suggested"), [{"came": True, "options": 3}])

	def test_plan_lesson_edits_saved_as_typed_count_once_an_hour(self):
		frappe.cache.delete_value(f"lms_telemetry_once:ai_plan_lesson_edited_lumi:{frappe.session.user}")
		for _edit in range(3):
			telemetry.ai_plan_lesson_edited("lumi")
		self.assertEqual(self._sent("ai_plan_lesson_edited"), [{"kind": "lumi"}])

	def test_a_reply_said_aloud_counts_as_spoken_once_it_is_accepted(self):
		from lms.lms.ai import api, conversation

		with (
			patch.object(conversation, "lesson_reply", return_value={}),
			patch.object(conversation, "record_spoken") as record,
		):
			api.lesson_reply("session-x", "I would tell the IC", spoken=1)
			api.lesson_reply("session-x", "I would tell the IC")
		record.assert_called_once_with("session-x")
		with (
			patch.object(conversation, "lesson_reply", side_effect=frappe.ValidationError),
			patch.object(conversation, "record_spoken") as record,
		):
			self.assertRaises(frappe.ValidationError, api.lesson_reply, "session-x", "Hi", spoken=1)
		record.assert_not_called()
