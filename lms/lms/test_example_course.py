# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from lms.demo import phishing
from lms.demo.demo_data import clear_demo_data, create_demo_data
from lms.lms.ai import example
from lms.lms.ai.api import example_content, make_example_batch_mine, make_example_mine
from lms.lms.telemetry import demo_batch, demo_course
from lms.lms.test_helpers import BaseTestUtils


class TestMakeItMine(BaseTestUtils):
	def setUp(self):
		super().setUp()
		clear_demo_data()
		self.admin = self._create_user("mine.admin@example.com", "Mine", "Admin", ["Moderator"])
		create_demo_data({"email": self.admin.email})
		frappe.set_user(self.admin.name)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_the_drafter_is_told_to_keep_the_examples_lessons(self):
		self.assertEqual(
			example.shape_note(demo_course()),
			"Plan exactly these activities, in this order: Lesson, Scenario, Role-play, Check.",
		)

	def test_a_new_draft_takes_the_examples_settings_and_leaves_it_alone(self):
		with patch("lms.lms.ai.course_plan.draft") as draft:
			course = make_example_mine("Handle a refund request calmly")

		draft.assert_called_once_with(course)
		values = frappe.db.get_value(
			"LMS Course", course, ["ai_goal", "key_ideas", "passing_score", "published"], as_dict=True
		)
		self.assertEqual(values.ai_goal, "Handle a refund request calmly")
		self.assertEqual(values.key_ideas, phishing.SETTINGS["key_ideas"])
		self.assertEqual(values.passing_score, phishing.SETTINGS["passing_score"])
		self.assertFalse(values.published)
		self.assertEqual(
			frappe.get_all("Course Instructor", {"parent": course}, pluck="instructor"), [self.admin.name]
		)
		self.assertEqual(frappe.db.get_value("LMS Course", demo_course(), "title"), phishing.TITLE)

	def test_the_offer_stops_once_the_admin_teaches_a_course_of_their_own(self):
		self.assertFalse(example_content()["has_own_course"])
		frappe.set_user("Administrator")
		self._create_course("Mine Own Course", instructor=self.admin.name)
		frappe.set_user(self.admin.name)
		self.assertTrue(example_content()["has_own_course"])

	def test_a_batch_made_mine_runs_the_new_course_on_the_examples_schedule(self):
		with patch("lms.lms.ai.course_plan.draft"):
			made = make_example_batch_mine("Handle a refund request calmly")

		batch = frappe.get_doc("LMS Batch", made["batch"])
		example_batch = frappe.get_doc("LMS Batch", demo_batch())
		self.assertEqual([row.course for row in batch.courses], [made["course"]])
		self.assertEqual([row.instructor for row in batch.instructors], [self.admin.name])
		self.assertFalse(batch.published)
		self.assertEqual(frappe.utils.getdate(batch.start_date).weekday(), 0)
		self.assertEqual(str(batch.start_time), str(example_batch.start_time))
		self.assertEqual(batch.title, example.UNTITLED_BATCH)

		# Once the course is drafted, the batch takes its title.
		frappe.db.set_value(
			"LMS Course",
			made["course"],
			{"title": "Calm Refunds", "ai_status": "Ready", "drafting_session": "x"},
		)
		with patch(
			"lms.lms.ai.course_plan.drafting_state",
			return_value=frappe._dict(status="Ready", draft_error=None),
		):
			example.state(made["course"], made["batch"])
		self.assertEqual(frappe.db.get_value("LMS Batch", made["batch"], "title"), "Calm Refunds")

	def test_it_needs_a_goal(self):
		with self.assertRaises(frappe.ValidationError):
			make_example_mine("   ")

	def test_with_a_document_the_draft_starts_once_it_is_read(self):
		with patch("lms.lms.ai.course_plan.draft") as draft, patch("lms.lms.ai.material.add_sources"):
			course = example.make_mine(
				demo_course(), "Handle a refund request calmly", "/private/files/x.pdf"
			)
			draft.assert_not_called()

			with patch("lms.lms.ai.material.is_reading", return_value=True):
				self.assertEqual(example.state(course)["status"], "Reading")
			draft.assert_not_called()

			self.assertEqual(example.state(course)["status"], "Drafting")
			draft.assert_called_once_with(course)

	def test_a_learner_cannot_make_one(self):
		frappe.set_user("Administrator")
		learner = self._create_user("mine.learner@example.com", "Mine", "Learner", ["LMS Student"])
		frappe.set_user(learner.name)
		with self.assertRaises(frappe.PermissionError):
			make_example_mine("Handle a refund request calmly")
