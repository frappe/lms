import json

import frappe

from lms.lms.ai import api, course_learning, course_plan, learner, quiz_pick
from lms.lms.ai.course_learning import plan_lessons
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.test_course_plan import _plan
from lms.lms.test_helpers import BaseTestUtils


def _plan_with_a_bank() -> dict:
	"""Three key ideas and two questions on each, so a check of four has room to choose."""
	plan = _plan()
	plan["activities"][0]["points"] = [
		{"heading": "Know two ways out", "body": "Every floor has two.", "source": ""},
		{"heading": "Stairs, never the lift", "body": "Lifts can stop.", "source": ""},
		{"heading": "Meet at the point", "body": "Wait to be counted.", "source": ""},
	]
	plan["activities"][2]["questions"] = [
		{
			"idea": idea,
			"question": f"Question {idea}.{n}",
			"options": ["Right", "Wrong"],
			"answer_index": 0,
			"explanation": "Because.",
		}
		for idea in range(3)
		for n in range(2)
	]
	return plan


class TestAICourseAccess(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.creator = self._create_user("ai.creator@example.com", "AI", "Creator", roles=["Course Creator"])
		self.other = self._create_user("ai.other@example.com", "Other", "Creator", roles=["Course Creator"])
		self.learner = self._create_user("ai.learner@example.com", "AI", "Learner", roles=["LMS Student"])

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _course(self) -> str:
		frappe.set_user(self.creator.name)
		course = api.create_ai_course(goal="Leave the building safely")
		frappe.set_user("Administrator")
		self.addCleanup(self._remove, course)
		return course

	def _remove(self, course: str):
		frappe.set_user("Administrator")
		frappe.db.delete("LMS Lesson Evidence", {"course": course})
		frappe.db.delete("LMS Quiz Submission", {"course": course})
		for name in frappe.get_all("LMS Enrollment", {"course": course}, pluck="name"):
			frappe.delete_doc("LMS Enrollment", name, force=True)
		course_plan.clear_outline(course)
		frappe.delete_doc("LMS Course", course, force=True)

	def test_a_course_creator_builds_their_own_course_with_ai(self):
		course = self._course()
		frappe.set_user(self.creator.name)
		data = api.get_ai_course(course)
		self.assertEqual(data["ai_goal"], "Leave the building safely")
		self.assertTrue(data["built_with_ai"])

	def test_another_creator_cannot_build_it(self):
		course = self._course()
		frappe.set_user(self.other.name)
		self.assertRaises(frappe.PermissionError, api.get_ai_course, course)
		self.assertRaises(frappe.PermissionError, api.draft_plan, course)

	def test_a_learner_cannot_create_one(self):
		frappe.set_user(self.learner.name)
		self.assertRaises(frappe.PermissionError, api.create_ai_course, "Fire exits")

	def test_a_preview_is_not_an_enrollment(self):
		course = self._course()
		course = course_plan.apply_plan(course, _plan())
		from lms.lms.student_view import enroll_in_course

		frappe.set_user(self.creator.name)
		enroll_in_course(course)  # what Student view's Enrolled does
		enrollment = frappe.db.get_value("LMS Enrollment", {"course": course, "member": self.creator.name})

		self.assertEqual(frappe.db.get_value("LMS Enrollment", enrollment, "member_type"), "Staff")
		self.assertEqual(course_learning.course_summary(course)["enrolled"], 0)
		self.assertFalse(frappe.db.get_value("LMS Course", course, "enrollments"))
		# Trying it out does not lock the plan.
		frappe.set_user("Administrator")
		course_learning._save_evidence(
			frappe.get_doc("LMS Enrollment", enrollment), learner.course_ai_lessons(course)[0][0], "lumi"
		)
		course_plan.refuse_if_started(course)

	def test_the_check_comes_back_to_the_ideas_they_found_hard(self):
		course = self._course()
		course = course_plan.apply_plan(course, _plan_with_a_bank())
		frappe.db.set_value("LMS Course", course, "published", 1)
		lessons = {row["kind"]: row["name"] for row in plan_lessons(course)}
		quiz = learner.ai_block(lessons["quiz"], "quiz")["quiz"]
		frappe.db.set_value("LMS Quiz", quiz, "limit_questions_to", 4)
		enrollment = self._create_enrollment(self.learner.name, course)
		# Lumi had to teach idea 1, and the learner then missed it twice.
		frappe.get_doc(
			{
				"doctype": "LMS Lesson Evidence",
				"enrollment": enrollment.name,
				"course": course,
				"lesson": lessons["lumi"],
				"member": self.learner.name,
				"kind": "lumi",
				"idea_state": json.dumps(
					{"0": {"confirmed": True}, "1": {"confirmed": True, "taught": True, "misses": 2}}
				),
			}
		).insert()

		frappe.set_user(self.learner.name)
		shown = get_quiz_with_questions(quiz)
		names = [row["question"] for row in shown["quiz"]["questions"]]
		ideas_shown = [frappe.db.get_value("LMS Question", name, "key_idea") for name in names]

		self.assertEqual(len(names), 4)
		self.assertEqual(sorted(set(ideas_shown)), [0, 1, 2])
		self.assertEqual(ideas_shown.count(1), 2)
		# Learners get the questions from their attempt, which draws the same pick.
		started = start_quiz_attempt(quiz)
		self.assertEqual(set(started["questions"]), set(names))
		self.assertEqual(set(started["questions_by_name"]), set(names))
		# The page reloads a picked quiz before a retake, for the next attempt's pick.
		self.assertEqual(shown["quiz"].get("personal_pick"), 1)
		# The same attempt shows the same questions.
		self.assertEqual(
			quiz_pick.personal_questions(shown["quiz"] | {"questions": _rows(quiz)}, self.learner.name), names
		)

		frappe.set_user("Administrator")
		other = next(
			row.question for row in frappe.get_doc("LMS Quiz", quiz).questions if row.question not in names
		)
		submission = frappe.get_doc(
			{
				"doctype": "LMS Quiz Submission",
				"quiz": quiz,
				"course": course,
				"member": self.learner.name,
				"passing_percentage": 80,
				"result": [{"question_name": other, "answer": "Right", "marks": 1, "marks_out_of": 1}],
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "this attempt showed you", submission.insert)

	def test_material_is_only_a_file_the_author_uploaded(self):
		course = self._course()
		frappe.set_user("Administrator")
		private = frappe.get_doc(
			{"doctype": "File", "file_name": "salaries.txt", "content": "secret", "is_private": 1}
		).insert()
		self.addCleanup(frappe.delete_doc, "File", private.name, force=True)
		frappe.set_user(self.creator.name)
		with self.assertRaises(frappe.PermissionError):
			api.add_source(course, private.file_url)

	def test_material_never_opens_as_a_web_page(self):
		course = self._course()
		frappe.set_user(self.creator.name)
		page = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "notes.html",
				"content": "<script>alert(1)</script>",
				"is_private": 1,
			}
		).insert()
		self.addCleanup(frappe.db.delete, "File", page.name)
		with self.assertRaises(frappe.ValidationError):
			api.add_source(course, page.file_url)

		# A file that is already material, of whatever type, downloads instead of opening.
		frappe.db.set_value("LMS Course", course, "source_files", json.dumps({"notes": page.file_url}))
		frappe.local.response = frappe._dict()
		api.source_file("notes", course)
		self.assertEqual(frappe.local.response.display_content_as, "attachment")

	def test_a_course_is_material_only_for_someone_who_builds_it(self):
		course = self._course()
		frappe.set_user("Administrator")
		theirs = self._create_course("Someone Else's Draft", instructor=self.other.name)
		theirs.db_set("published", 0)
		self.addCleanup(frappe.delete_doc, "LMS Course", theirs.name, force=True)
		frappe.set_user(self.creator.name)
		# Another instructor's unpublished course would reach learners through Lumi.
		with self.assertRaises(frappe.PermissionError):
			api.add_course(course, theirs.name)
		with self.assertRaises(frappe.ValidationError):
			api.add_course(course, course)

	def test_a_course_written_by_hand_is_never_drafted_over(self):
		frappe.set_user("Administrator")
		written = self._create_course("Written By Hand Course", instructor=self.creator.name).name
		self.addCleanup(frappe.delete_doc, "LMS Course", written, force=True)
		frappe.set_user(self.creator.name)
		with self.assertRaises(frappe.ValidationError):
			api.draft_plan(written)
		with self.assertRaises(frappe.ValidationError):
			written = course_plan.apply_plan(written, _plan())

	def test_a_learner_never_receives_the_answers_in_the_lesson(self):
		from lms.lms.doctype.course_lesson.course_lesson import get_lesson
		from lms.lms.test_course_learning import _plan_with_scenario

		course = self._course()
		course = course_plan.apply_plan(course, _plan_with_scenario())
		frappe.db.set_value("LMS Course", course, "published", 1)
		self._create_enrollment(self.learner.name, course)
		frappe.set_user(self.learner.name)
		for number in (2, 3):  # the scenario, then the role-play
			content = get_lesson(course, 1, number)["content"]
			data = json.loads(content)["blocks"][0]["data"]
			self.assertNotIn("rubric", data)
			for choice in data.get("choices") or []:
				self.assertEqual(set(choice), {"text"})
		frappe.set_user(self.creator.name)
		author_view = json.loads(get_lesson(course, 1, 2)["content"])["blocks"][0]["data"]
		self.assertIn("correct", author_view["choices"][0])

	def test_the_grader_grades_only_the_role_play_it_was_opened_for(self):
		from frappe.flow.lib.tool import ToolContext

		from lms.lms.ai import tools

		ctx = ToolContext(
			session_id="not-a-grading-session", agent="lms/Learning Grader", user="Administrator"
		)
		with self.assertRaises(frappe.PermissionError):
			tools.submit_grade.func(
				evidence="someone-else", score=0, passed=False, criteria=[], feedback="", ctx=ctx
			)


def _rows(quiz: str) -> list[dict]:
	return [{"question": row.question} for row in frappe.get_doc("LMS Quiz", quiz).questions]
