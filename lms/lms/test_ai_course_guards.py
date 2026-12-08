# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from lms.demo.demo_data import clear_demo_data, create_demo_data
from lms.lms.ai import course_learning, learner, material, setup
from lms.lms.dashboard.course import get_course_students
from lms.lms.telemetry import demo_course
from lms.lms.test_helpers import BaseTestUtils


class TestAICourseGuards(BaseTestUtils):
	"""Locked lessons, scores, first material and a migrate without AI, on the example course."""

	def setUp(self):
		super().setUp()
		clear_demo_data()
		self.admin = self._create_user("guards.admin@example.com", "Guards", "Admin", ["Moderator"])
		create_demo_data({"email": self.admin.email})
		self.course = demo_course()
		self.outline = learner.Outline(self.course)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_locked_lesson_cannot_be_opened(self):
		frappe.db.set_value("LMS Course", self.course, "enforce_lesson_completion", 1)
		roleplay = next(row.name for row in self.outline.lessons if self.outline.kind(row.name) == "roleplay")
		frappe.set_user("lena.fischer@example.com")
		with self.assertRaises(frappe.PermissionError):
			course_learning.lesson_state(roleplay)

	def test_a_learner_with_nothing_graded_has_no_score(self):
		frappe.set_user(self.admin.email)
		# Rows name students by username; a Moderator also gets their email.
		rows = {row["email"]: row for row in get_course_students(self.course, page_length=50)["rows"]}
		self.assertIsNone(rows["kabir.shah@example.com"]["score"])
		self.assertIsNotNone(rows["anika.rao@example.com"]["score"])

	def test_material_shows_while_waiting_for_its_knowledge_base(self):
		frappe.db.set_value("LMS Course", self.course, "knowledge_base", None)
		frappe.cache.delete_value(f"{material.READING_CACHE}:{self.course}")
		material.set_reading(self.course, "Policy.pdf", 0, 0)
		try:
			sources = material.course_sources(self.course)
		finally:
			frappe.cache.delete_value(f"{material.READING_CACHE}:{self.course}")
		self.assertEqual([source["status"] for source in sources], ["Reading"])

	def test_a_migrate_without_ai_leaves_the_agents_alone(self):
		not_connected = frappe.ValidationError("AI is not connected yet.")
		with (
			patch.object(frappe.db, "exists", return_value=False),
			patch.object(setup, "chat_model", side_effect=not_connected),
			patch.object(setup, "ensure_agents") as ensure,
		):
			setup.refresh_agents()
		ensure.assert_not_called()

	def test_the_plan_tab_saves_the_title_and_description(self):
		from lms.lms.ai.api import save_ai_course

		frappe.set_user(self.admin.email)
		saved = save_ai_course(
			self.course, {"title": "Spot a fake invoice", "short_introduction": "Catch it."}
		)
		self.assertEqual((saved["title"], saved["short_introduction"]), ("Spot a fake invoice", "Catch it."))
