# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from lms.demo import phishing
from lms.demo.demo_data import clear_demo_data, create_demo_data
from lms.lms import onboarding
from lms.lms.ai import learner
from lms.lms.ai.tools import GoalPlan
from lms.lms.telemetry import demo_batch, demo_course
from lms.lms.test_helpers import BaseTestUtils


class TestDemoData(BaseTestUtils):
	def setUp(self):
		super().setUp()
		clear_demo_data()
		self.real_user = self._create_user("real.user@example.com", "Real", "User", ["LMS Student"])
		self.real_user.db_set("user_image", "/files/real.png")
		self.admin = self._create_user("demo.admin@example.com", "Demo", "Admin", ["Moderator"])

	def _create(self):
		create_demo_data({"email": self.admin.email})

	def test_the_example_plan_is_one_the_drafter_could_save(self):
		GoalPlan.model_validate(phishing.PLAN)

	def test_the_admin_teaches_the_example_course_and_batch(self):
		"""So they open, change and run both, and both show on their home as examples."""
		self._create()

		course = frappe.get_doc("LMS Course", demo_course())
		self.assertEqual([row.instructor for row in course.instructors], [self.admin.name])
		self.assertTrue(course.published and course.built_with_ai)
		batch = frappe.get_doc("LMS Batch", demo_batch())
		self.assertEqual([row.instructor for row in batch.instructors], [self.admin.name])
		self.assertEqual([row.course for row in batch.courses], [course.name])
		self.assertEqual((course.category, batch.category), (phishing.CATEGORY, phishing.CATEGORY))

	def test_the_example_course_has_every_kind_of_lesson(self):
		self._create()

		outline = learner.Outline(demo_course())
		kinds = [
			outline.kind(row.name) or ("quiz" if outline.quiz(row.name) else None) for row in outline.lessons
		]
		# The course ends on its check: its end steps sit in the lesson sidebar, not a Finish lesson.
		self.assertEqual(kinds, [None, "lumi", "scenario", "roleplay", "quiz"])
		self.assertEqual(outline.lessons[0].title, phishing.INTRO_TITLE)

	def test_sample_learners_are_at_every_stage(self):
		self._create()

		rows = {
			row.member: row
			for row in frappe.get_all(
				"LMS Enrollment",
				{"course": demo_course()},
				["member", "progress", "passed_on", "started_on", "score"],
			)
		}
		passed = [m for m, row in rows.items() if row.passed_on]
		self.assertEqual(sorted(passed), ["anika.rao@example.com", "daniel.okafor@example.com"])
		stuck = rows["sofia.marin@example.com"]
		self.assertTrue(stuck.started_on and not stuck.passed_on)
		self.assertTrue(rows["kabir.shah@example.com"].started_on)
		self.assertFalse(rows["lena.fischer@example.com"].started_on)
		self.assertEqual(
			frappe.db.count("LMS Batch Enrollment", {"batch": demo_batch()}), len(phishing.LEARNERS)
		)

	def test_demo_data_leaves_existing_users_alone(self):
		self._create()

		self.assertEqual(frappe.db.get_value("User", self.real_user.name, "user_image"), "/files/real.png")
		self.assertNotIn("Moderator", frappe.get_roles(self.real_user.name))

	def test_demo_learners_get_no_confirmation_mail(self):
		"""The demo's learners are sample addresses: the site's email account must not mail them."""
		self._create()

		sent = frappe.get_all(
			"LMS Batch Enrollment", {"batch": demo_batch()}, pluck="confirmation_email_sent"
		)
		self.assertEqual(set(sent), {1})

	def test_clear_demo_data_removes_the_example_and_its_learners(self):
		self._create()
		course, batch = demo_course(), demo_batch()
		quizzes = frappe.get_all("LMS Quiz", {"drafted_for_course": course}, pluck="name")
		clear_demo_data()

		self.assertFalse(frappe.db.exists("LMS Course", course))
		self.assertFalse(frappe.db.exists("LMS Batch", batch))
		self.assertFalse(frappe.db.exists("LMS Quiz", {"name": ["in", quizzes]}))
		self.assertFalse(frappe.db.exists("User", {"email": phishing.LEARNERS[0]["email"]}))
		self.assertTrue(frappe.db.exists("User", self.admin.name))
		self.assertTrue(frappe.db.exists("User", self.real_user.name))
		self.assertIsNone(demo_course())
		# A real batch made later with the demo's title would get the same name.
		self.assertIsNone(demo_batch())

	def test_clear_demo_data_keeps_a_real_account_on_a_sample_address(self):
		"""E-21"""
		staff = self._create_user("john.doe@example.com", "John", "Doe", ["Moderator"])
		self._create()
		clear_demo_data()

		self.assertTrue(frappe.db.exists("User", staff.name))

	def test_the_clear_endpoint_refuses_a_site_without_demo_data(self):
		"""E-21"""
		frappe.db.set_single_value("LMS Settings", "demo_data_present", 0)
		with self.assertRaises(frappe.ValidationError):
			onboarding.clear_demo_data()

	def _real_batch_with_the_demo_title(self):
		instructor = self._create_user(
			"cohort.lead@example.com", "Cohort", "Lead", ["Moderator"], "System User"
		)
		course = self._create_course(title="Real Cohort Course", instructor=instructor.name)
		return frappe.get_doc(
			{
				"doctype": "LMS Batch",
				"title": phishing.BATCH_TITLE,
				"description": "A cohort of our own.",
				"batch_details": "<p>A cohort of our own.</p>",
				"start_date": frappe.utils.add_days(frappe.utils.today(), 7),
				"end_date": frappe.utils.add_days(frappe.utils.today(), 37),
				"start_time": "10:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"instructors": [{"instructor": instructor.name}],
				"courses": [{"course": course.name}],
			}
		).insert()

	def test_clear_demo_data_keeps_a_real_batch_with_the_demo_title(self):
		"""A real batch may share the demo batch's title, say a copy of it; only the demo goes."""
		course = self._create_course(title="Real Cohort Course", instructor=self.admin.name)
		self._create_evaluator(self.admin.name)
		real = self._create_batch(
			course.name, instructor=self.admin.name, title=phishing.BATCH_TITLE, evaluator=self.admin.name
		)
		self._create()
		clear_demo_data()

		self.assertTrue(frappe.db.exists("LMS Batch", real.name))

	def test_deleting_the_demo_batch_forgets_it(self):
		self._create()
		frappe.delete_doc("LMS Batch", demo_batch())

		self.assertIsNone(demo_batch())

	def test_clear_demo_data_keeps_a_real_batch_that_took_the_demo_batch_name(self):
		"""A batch is named after its title, so a real one made after the sample was deleted
		gets the sample's name."""
		self._create()
		name = demo_batch()
		frappe.delete_doc("LMS Batch", name)
		real = self._real_batch_with_the_demo_title()
		self.assertEqual(real.name, name)

		clear_demo_data()

		self.assertTrue(frappe.db.exists("LMS Batch", real.name))

	def test_setup_can_run_again_on_a_site_that_kept_its_sample_course(self):
		self._create()
		user, course = frappe.session.user, demo_course()
		courses = frappe.db.count("LMS Course")

		with patch("frappe.log_error") as log_error:
			self._create()

		log_error.assert_not_called()
		self.assertEqual(frappe.session.user, user)
		self.assertEqual(demo_course(), course)
		self.assertEqual(frappe.db.count("LMS Course"), courses)

	def test_a_failed_demo_leaves_the_request_as_the_user_who_ran_it(self):
		def fails_as_the_learner(course, member, spec):
			frappe.session.user = member
			raise frappe.ValidationError

		user = frappe.session.user
		with (
			patch("lms.demo.demo_data.play", side_effect=fails_as_the_learner),
			patch("frappe.log_error"),
		):
			self._create()
		self.assertEqual(frappe.session.user, user)
		self.assertIsNone(demo_course())
