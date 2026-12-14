import json
from unittest.mock import patch

import frappe

from lms.lms.ai import course_plan
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_editorjs_blocks


def _plan(title: str = "Fire exits") -> dict:
	return {
		"title": title,
		"outcome": "Leave the building safely when the alarm sounds.",
		"acknowledgement_text": "I know my nearest exit.",
		"activities": [
			{
				"activity_type": "Lesson",
				"title": "Why exits matter",
				"summary": "The rules behind every exit.",
				"minutes": 6,
				"points": [{"heading": "Know two ways out", "body": "Every floor has two.", "source": ""}],
			},
			{
				"activity_type": "Role-play",
				"title": "Calm a visitor",
				"summary": "Guide a nervous visitor out.",
				"minutes": 5,
				"cast": "maya",
				"character_role": "Visitor",
				"learner_task": "Lead them to the stairs",
				"opening_line": "Which way do I go?",
				"rubric": [{"criterion": "Stays calm", "good": "Short, clear directions"}],
			},
			{
				"activity_type": "Check",
				"title": "Exit check",
				"summary": "Five questions.",
				"minutes": 4,
				"questions": [
					{
						"idea": 0,
						"question": "How many ways out does each floor have?",
						"options": ["One", "Two", "Three"],
						"answer_index": 1,
						"explanation": "Every floor has two.",
					},
					{
						"idea": 0,
						"question": "Do you use the lift in a fire?",
						"options": ["Yes", "No"],
						"answer_index": 1,
						"explanation": "Use the stairs.",
					},
				],
			},
		],
	}


real_exists = frappe.db.exists


class TestCoursePlan(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.course = course_plan.create(goal="Leave the building safely")
		self.addCleanup(self._remove_course)

	def _remove_course(self):
		frappe.set_user("Administrator")
		course_plan.clear_outline(self.course)
		frappe.delete_doc("LMS Course", self.course, force=True)

	def _lessons(self) -> list[dict]:
		chapters = frappe.get_all("Course Chapter", filters={"course": self.course}, pluck="name")
		self.assertEqual(len(chapters), 1)
		rows = frappe.get_all(
			"Lesson Reference", filters={"parent": chapters[0]}, fields=["lesson"], order_by="idx asc"
		)
		return [frappe.get_doc("Course Lesson", row.lesson) for row in rows]

	def test_a_new_ai_course_gets_its_knowledge_base_with_its_first_material(self):
		"""A site with no embedding model refused the knowledge base, so making any AI course failed,
		the example course setup makes among them."""
		from lms.lms.ai import material

		course = frappe.db.get_value("LMS Course", self.course, ["knowledge_base", "ai_goal"], as_dict=True)
		self.assertFalse(course.knowledge_base)
		self.assertEqual(course.ai_goal, "Leave the building safely")
		self.assertTrue(frappe.db.get_value("LMS Course", self.course, "built_with_ai"))

		# Flow makes the knowledge base only with an embedding model; the course keeps its name.
		made = []

		def knowledge(name):
			made.append(name)
			return frappe._dict(name=name)

		frappe.set_user("Administrator")
		with patch("frappe.flow.knowledge.knowledge.Knowledge", side_effect=knowledge):
			first = material.knowledge_base(self.course).name
			self.assertEqual(frappe.db.get_value("LMS Course", self.course, "knowledge_base"), first)
			self.assertEqual(material.knowledge_base(self.course).name, first)
		self.assertEqual(made, [f"Course {self.course}", first])

	def test_the_plan_becomes_lessons_and_a_quiz(self):
		self.course = course_plan.apply_plan(self.course, _plan())

		course = frappe.get_doc("LMS Course", self.course)
		self.assertEqual(course.title, "Fire exits")
		self.assertEqual(course.short_introduction, "Leave the building safely when the alarm sounds.")
		self.assertEqual(course.ai_status, "Ready")
		self.assertEqual(course.estimated_minutes, 15)

		lessons = self._lessons()
		self.assertEqual(
			[lesson.title for lesson in lessons],
			["Why exits matter", "Calm a visitor", "Exit check"],
		)
		blocks = [get_editorjs_blocks(lesson.content)[0] for lesson in lessons]
		self.assertEqual([block["type"] for block in blocks], ["lumi", "roleplay", "quiz"])
		self.assertEqual(blocks[0]["data"]["points"][0]["heading"], "Know two ways out")
		self.assertEqual(blocks[1]["data"]["opening_line"], "Which way do I go?")

		quiz = frappe.get_doc("LMS Quiz", blocks[2]["data"]["quiz"])
		self.assertEqual(quiz.drafted_for_course, self.course)
		self.assertEqual(len(quiz.questions), 2)
		right = frappe.get_doc("LMS Question", quiz.questions[0].question)
		self.assertTrue(right.is_correct_2)
		self.assertFalse(right.is_correct_1)

	def test_the_about_text_says_more_than_the_outcome(self):
		about = "Fire alarms go off when you least expect them. This course walks you through it."
		self.course = course_plan.apply_plan(self.course, {**_plan(), "about": about})
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "description"), f"<p>{about}</p>")

	def test_a_plan_without_about_text_shows_its_outcome(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		self.assertEqual(
			frappe.db.get_value("LMS Course", self.course, "description"),
			"<p>Leave the building safely when the alarm sounds.</p>",
		)

	def test_rebuilding_replaces_the_draft(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		self.course = course_plan.apply_plan(self.course, _plan("Fire exits again"))

		self.assertEqual(len(self._lessons()), 3)
		self.assertEqual(frappe.db.count("LMS Quiz", {"drafted_for_course": self.course}), 1)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "title"), "Fire exits")

	def test_a_rebuild_undoes_every_learners_progress(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		lesson = self._lessons()[0]
		learner = self._create_user("plan.learner@example.com", "Plan", "Learner", roles=["LMS Student"])
		enrollment = self._enroll(learner.name)
		self._progress(lesson, learner.name)
		frappe.db.set_value("LMS Enrollment", enrollment, "progress", 33)
		# Left by someone no longer enrolled: it goes too, or the new plan counts it.
		gone = self._create_user("plan.gone@example.com", "Plan", "Gone", roles=["LMS Student"])
		self._progress(lesson, gone.name)

		# Without the author's yes, a plan that lands on a started course is refused.
		self.assertRaises(frappe.ValidationError, course_plan.apply_plan, self.course, _plan())
		self.assertTrue(frappe.db.exists("LMS Course Progress", {"course": self.course}))

		frappe.cache.set_value(course_plan._reset_agreed_key(self.course), 1)
		self.course = course_plan.apply_plan(self.course, _plan())

		self.assertEqual(len(self._lessons()), 3)
		self.assertFalse(frappe.db.exists("LMS Course Progress", {"course": self.course}))
		self.assertFalse(frappe.cache.get_value(course_plan._reset_agreed_key(self.course)))
		self.assertEqual(frappe.db.get_value("LMS Enrollment", enrollment, "progress"), 0)
		self.assertFalse(course_plan.has_started(self.course))

	# Guards a rebuild clearing a sign-off given in person, before any lesson: it counts as started,
	# so the rebuild asks first, and one nobody confirmed is refused and keeps it.
	def test_a_sign_off_counts_as_started_and_survives_an_unconfirmed_rebuild(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		enrollment = self._enroll("Administrator")
		frappe.db.set_value("LMS Enrollment", enrollment, "signed_off_by", "Administrator")

		self.assertEqual(course_plan.started_learners(self.course), ["Administrator"])
		self.assertRaises(frappe.ValidationError, course_plan.apply_plan, self.course, _plan())
		self.assertEqual(frappe.db.get_value("LMS Enrollment", enrollment, "signed_off_by"), "Administrator")

	def _enroll(self, member: str) -> str:
		enrollment = frappe.get_doc({"doctype": "LMS Enrollment", "course": self.course, "member": member})
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		return enrollment.insert(ignore_permissions=True).name

	def _progress(self, lesson, member: str) -> None:
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		frappe.get_doc(
			{
				"doctype": "LMS Course Progress",
				"course": self.course,
				"chapter": lesson.chapter,
				"lesson": lesson.name,
				"member": member,
				"status": "Complete",
			}
		).insert(ignore_permissions=True)

	# Guards a plan locked by no one in the learner list: progress left by someone no longer
	# enrolled counted as a learner who had started.
	def test_only_learners_enrolled_now_lock_the_plan(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		lesson = self._lessons()[0]
		gone = self._create_user("plan.gone@example.com", "Plan", "Gone", roles=["LMS Student"])
		self._progress(lesson, gone.name)
		self.assertFalse(course_plan.has_started(self.course))

		learner = self._create_user("plan.learner3@example.com", "Plan", "Learner", roles=["LMS Student"])
		enrollment = self._enroll(learner.name)
		self._progress(lesson, learner.name)
		self.assertEqual(course_plan.started_learners(self.course), [learner.name])

		# Removed from the course, their progress goes with them.
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		frappe.delete_doc("LMS Enrollment", enrollment, force=True, ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists("LMS Course Progress", {"course": self.course, "member": learner.name})
		)
		self.assertFalse(course_plan.has_started(self.course))

	def test_a_started_course_refuses_a_rebuild_before_the_drafter_works(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		lesson = self._lessons()[0]
		learner = self._create_user("plan.learner2@example.com", "Plan", "Learner", roles=["LMS Student"])
		self._enroll(learner.name)
		self._progress(lesson, learner.name)

		self.assertTrue(course_plan.has_started(self.course))
		self.assertRaisesRegex(
			frappe.ValidationError, "Learners have started", course_plan.draft, self.course
		)
		# The plan in place stays on the page: the course never went back to drafting.
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "ai_status"), "Ready")

		# A started course can be rebuilt, after agreeing to reset, so a failed rebuild is still told.
		from lms.lms.ai import api

		frappe.db.set_value("LMS Course", self.course, "draft_error", "The plan did not come through.")
		shown = api.get_ai_course(self.course)
		self.assertTrue(shown["started"])
		self.assertEqual(shown["draft_error"], "The plan did not come through.")
		self.assertEqual(len(shown["lessons"]), 3)

	def test_a_rebuild_that_fails_leaves_the_earlier_plan_ready(self):
		from unittest.mock import patch

		self.course = course_plan.apply_plan(self.course, _plan())
		frappe.db.set_value("LMS Course", self.course, {"ai_status": "Drafting", "drafting_session": "s1"})
		real = frappe.db.get_value

		def get_value(doctype, *args, **kwargs):
			if doctype == "Flow Run":
				return frappe._dict(status="Failed", error=None)
			return real(doctype, *args, **kwargs)

		with (
			patch("frappe.flow.lib.session.sync_with_retry"),
			patch.object(frappe, "get_doc"),
			patch.object(frappe.db, "get_value", side_effect=get_value),
		):
			state = course_plan.drafting_state(self.course)
		self.assertEqual(state.status, "Ready")
		self.assertTrue(state.draft_error)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "ai_status"), "Ready")

	# Guards deleting a course AI built: its drafted check linked back to it, and the delete was refused.
	def test_deleting_the_course_takes_its_drafted_check(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		self.assertTrue(quiz)
		frappe.delete_doc("LMS Course", self.course)
		self.assertFalse(frappe.db.exists("LMS Quiz", quiz))

	def test_a_drafted_check_a_batch_uses_outlives_the_course(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		with patch.object(
			frappe.db,
			"exists",
			side_effect=lambda doctype, *a, **k: doctype == "LMS Assessment"
			or (doctype not in ("LMS Quiz Submission",) and real_exists(doctype, *a, **k)),
		):
			self.assertEqual(course_plan.drafted_quizzes(self.course), [])
		self.assertTrue(quiz)

	def test_a_drafted_check_in_another_lesson_or_a_timetable_outlives_the_course(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		for used in ("LMS Batch Timetable", "Course Lesson"):
			with patch.object(
				frappe.db,
				"exists",
				side_effect=lambda doctype, *a, used=used, **k: doctype == used
				or (
					doctype != "LMS Quiz Submission"
					and doctype not in ("LMS Assessment", "LMS Batch Timetable", "Course Lesson")
					and real_exists(doctype, *a, **k)
				),
			):
				self.assertEqual(course_plan.drafted_quizzes(self.course), [], used)
		self.assertTrue(quiz)

	def test_a_drafted_check_somebody_took_outlives_the_course(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		with patch.object(course_plan, "drafted_quizzes", return_value=[]):
			frappe.delete_doc("LMS Course", self.course)
		self.assertTrue(frappe.db.exists("LMS Quiz", quiz))
		self.assertFalse(frappe.db.get_value("LMS Quiz", quiz, "drafted_for_course"))

	# Guards goals drawn from the first file alone when the author added two.
	def test_the_goal_writer_hears_of_every_document(self):
		from lms.lms.ai import outcome, prompts

		frappe.db.set_value(
			"LMS Course",
			self.course,
			"source_files",
			json.dumps(
				{
					"Data Breach Procedure": "/private/files/a.pdf",
					"Data Protection Policy": "/private/files/b.pdf",
				}
			),
		)
		said = []
		session = frappe._dict(name="S1", chat=said.append)
		with (
			patch("frappe.flow.lib.session.new_session", return_value=session),
			patch("lms.lms.ai.setup.ensure_agents"),
			patch("lms.lms.ai.material.course_sources", return_value=[{"title": "x"}]),
			patch("lms.lms.ai.material.is_reading", return_value=False),
			patch.object(course_plan, "material_for", return_value=""),
		):
			outcome.suggest(self.course)
		self.assertIn("Documents: Data Breach Procedure; Data Protection Policy", said[0])
		self.assertIn("every option draws on\nall of them", prompts.OUTCOME_WRITER)

	def test_a_draft_without_a_session_stays_drafting(self):
		frappe.db.set_value("LMS Course", self.course, "ai_status", "Drafting")
		self.assertEqual(course_plan.drafting_state(self.course).status, "Drafting")
