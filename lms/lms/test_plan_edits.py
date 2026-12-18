# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import json

import frappe

from lms.lms.ai import api, course_learning, course_plan, learner
from lms.lms.test_course_plan import _plan
from lms.lms.test_helpers import BaseTestUtils


def _add_finish(course: str) -> str:
	"""The Finish lesson a plan added before the end steps moved to the sidebar."""
	chapter = frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter")[0]
	count = frappe.db.count("Lesson Reference", {"parent": chapter})
	content = {"blocks": [{"id": frappe.generate_hash(length=10), "type": "finish", "data": {}}]}
	lesson = frappe.get_doc(
		{
			"doctype": "Course Lesson",
			"title": "Finish",
			"chapter": chapter,
			"course": course,
			"content": json.dumps(content),
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "Lesson Reference",
			"lesson": lesson.name,
			"idx": count + 1,
			"parent": chapter,
			"parenttype": "Course Chapter",
			"parentfield": "lessons",
		}
	).insert()
	return lesson.name


class TestPlanEdits(BaseTestUtils):
	"""Lessons come out of a plan, and a check's size is set, from the Plan tab."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.course = course_plan.create(goal="Leave the building safely")
		self.course = course_plan.apply_plan(self.course, _plan())
		self.addCleanup(self._remove_course)
		lessons = {row["kind"]: row for row in course_learning.plan_lessons(self.course)}
		self.lumi, self.check = lessons["lumi"], lessons["quiz"]

	def _remove_course(self):
		frappe.set_user("Administrator")
		course_plan.clear_outline(self.course)
		frappe.delete_doc("LMS Course", self.course, force=True)

	def test_a_removed_lesson_leaves_the_plan_and_its_minutes_the_estimate(self):
		course_learning.remove_lesson(self.lumi["name"])
		kinds = [row["kind"] for row in course_learning.plan_lessons(self.course)]
		self.assertEqual(kinds, ["roleplay", "quiz"])
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "estimated_minutes"), 9)

	def test_a_removed_check_takes_its_minutes_off_the_estimate(self):
		course_learning.remove_lesson(self.check["name"])
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "estimated_minutes"), 11)

	def test_a_removed_check_takes_its_drafted_quiz_with_it(self):
		quiz = self.check["quiz"]["name"]
		course_learning.remove_lesson(self.check["name"])
		self.assertFalse(frappe.db.exists("LMS Quiz", quiz))

	def test_a_check_deleted_from_the_content_tab_is_removed_as_the_plan_removes_it(self):
		from lms.lms.api import delete_lesson

		quiz = self.check["quiz"]["name"]
		chapter = frappe.db.get_value("Course Lesson", self.check["name"], "chapter")
		delete_lesson(self.check["name"], chapter)
		self.assertFalse(frappe.db.exists("Course Lesson", self.check["name"]))
		self.assertFalse(frappe.db.exists("LMS Quiz", quiz))
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "estimated_minutes"), 11)

	def test_a_lesson_is_not_deleted_through_a_chapter_it_is_not_in(self):
		from lms.lms.api import delete_lesson

		other = course_plan.apply_plan(course_plan.create(goal="Lock the door"), _plan())
		self.addCleanup(
			lambda: (course_plan.clear_outline(other), frappe.delete_doc("LMS Course", other, force=True))
		)
		chapter = frappe.get_all("Chapter Reference", {"parent": other}, pluck="chapter")[0]
		self.assertRaises(frappe.ValidationError, delete_lesson, self.lumi["name"], chapter)
		self.assertTrue(frappe.db.exists("Course Lesson", self.lumi["name"]))

	def test_a_taken_check_still_takes_its_minutes_off_the_estimate(self):
		from unittest.mock import patch

		# Taken, so its quiz stays when the lesson goes; it is still the plan's check.
		with patch.object(course_plan, "drafted_quizzes", return_value=[]):
			course_learning.remove_lesson(self.check["name"])
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "estimated_minutes"), 11)

	def test_an_own_quiz_lesson_takes_nothing_off_the_estimate(self):
		quiz = learner.Outline(self.course).quiz(self.check["name"])
		frappe.db.set_value("LMS Quiz", quiz, "drafted_for_course", None)
		before = frappe.db.get_value("LMS Course", self.course, "estimated_minutes")
		course_learning.remove_lesson(self.check["name"])
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "estimated_minutes"), before)

	def test_the_plans_chapter_is_not_deleted_whole(self):
		from lms.lms.api import delete_chapter

		chapter = frappe.db.get_value("Course Lesson", self.lumi["name"], "chapter")
		self.assertRaises(frappe.ValidationError, delete_chapter, chapter)
		self.assertTrue(frappe.db.exists("Course Lesson", self.lumi["name"]))

	def test_the_goal_stays_while_the_plan_drafts_from_it(self):
		from unittest.mock import patch

		goal = frappe.db.get_value("LMS Course", self.course, "ai_goal")
		drafting = frappe._dict(status="Drafting")
		with patch.object(course_plan, "drafting_state", return_value=drafting):
			self.assertRaises(
				frappe.ValidationError, api.save_ai_course, self.course, {"ai_goal": "Something else"}
			)
			api.save_ai_course(self.course, {"ai_goal": goal, "ai_notes": "Kept"})
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "ai_notes"), "Kept")

	def test_a_new_number_of_questions_forgets_the_picks_made_under_the_old_one(self):
		from lms.lms.ai import quiz_pick

		quiz = self.check["quiz"]["name"]
		frappe.cache.set_value(quiz_pick._key(quiz, "Administrator"), ["old"])
		course_learning.save_check(self.check["name"], "Check", 1)
		self.assertIsNone(quiz_pick.picked_for(quiz, "Administrator"))

	# A plan no longer ends with Finish, but courses drafted before still have one.
	def test_an_older_courses_finish_cannot_be_removed(self):
		finish = _add_finish(self.course)
		self.assertRaises(frappe.ValidationError, course_learning.remove_lesson, finish)
		self.assertTrue(frappe.db.exists("Course Lesson", finish))

	def test_a_new_plan_ends_without_a_finish_lesson(self):
		kinds = [row["kind"] for row in course_learning.plan_lessons(self.course)]
		self.assertNotIn("finish", kinds)

	def test_a_check_gives_each_learner_the_number_asked_and_the_course_keeps_it(self):
		course_learning.save_check(self.check["name"], "Exit check", 1)
		row = next(r for r in course_learning.plan_lessons(self.course) if r["kind"] == "quiz")
		self.assertEqual((row["title"], row["quiz"]["questions"]), ("Exit check", 1))
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "check_questions"), 1)

	def test_a_smaller_check_is_scored_out_of_its_new_size(self):
		course_learning.save_check(self.check["name"], "Exit check", 1)
		quiz = learner.Outline(self.course).quiz(self.check["name"])
		self.assertEqual(frappe.db.get_value("LMS Quiz", quiz, "total_marks"), 1)

	def test_a_quiz_not_drafted_for_the_course_keeps_its_own_permissions(self):
		quiz = learner.Outline(self.course).quiz(self.check["name"])
		frappe.db.set_value("LMS Quiz", quiz, "drafted_for_course", None)
		other = self._create_user("plan.coauthor@example.com", "Plan", "Coauthor", ["LMS Student"])
		frappe.set_user(other.name)
		self.assertRaises(
			frappe.PermissionError, course_learning.save_check, self.check["name"], "Exit check", 1
		)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("LMS Quiz", quiz, "limit_questions_to"), 0)

	def test_the_whole_bank_turns_the_limit_off(self):
		course_learning.save_check(self.check["name"], "Exit check", 2)
		quiz = learner.Outline(self.course).quiz(self.check["name"])
		self.assertEqual(frappe.db.get_value("LMS Quiz", quiz, "limit_questions_to"), 0)

	def test_a_check_size_outside_the_bank_is_refused(self):
		for size in (0, 3):
			self.assertRaises(
				frappe.ValidationError, course_learning.save_check, self.check["name"], "Exit check", size
			)

	def test_a_new_course_asks_five_questions(self):
		self.assertEqual(frappe.get_meta("LMS Course").get_field("check_questions").default, "5")

	def test_only_the_courses_authors_can_change_its_plan(self):
		learner_user = self._create_user("plan.edits@example.com", "Plan", "Edits", ["LMS Student"])
		frappe.set_user(learner_user.name)
		from lms.lms.api import delete_lesson

		chapter = frappe.db.get_value("Course Lesson", self.lumi["name"], "chapter")
		self.assertRaises(frappe.PermissionError, delete_lesson, self.lumi["name"], chapter)
		self.assertRaises(frappe.PermissionError, api.save_ai_check, self.check["name"], "x", 1)

	def test_the_plan_sets_the_courses_category(self):
		frappe.get_doc({"doctype": "LMS Category", "category": "Safety"}).insert(ignore_if_duplicate=True)
		self.assertEqual(api.save_ai_course(self.course, {"category": "Safety"})["category"], "Safety")
		self.assertRaises(frappe.LinkValidationError, api.save_ai_course, self.course, {"category": "Nope"})

	def test_the_plan_sets_the_about_text(self):
		saved = api.save_ai_course(self.course, {"description": "<p>Who it is for.</p>"})
		self.assertEqual(saved["description"], "<p>Who it is for.</p>")
