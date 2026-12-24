"""Adding and changing the lessons of an AI course."""

import json

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms import telemetry
from lms.lms.ai import course_plan, learner, quiz_pick
from lms.lms.ai.course_plan import delete_quiz
from lms.lms.ai.tools import MAX_KEY_IDEAS, MIN_KEY_IDEAS
from lms.lms.lessons.editing import remove_lesson_from_chapter
from lms.lms.lessons.outline import get_lesson_icon


def save_lesson_block(lesson: str, title: str | None, data: dict) -> None:
	"""An instructor's change to a lesson's AI part, from the Plan tab: its title and block data."""
	kind = learner.lesson_kind(lesson)
	if not kind:
		frappe.throw(_("This lesson has no AI part."), title=_("Not an AI Lesson"))
	if kind == "lumi":
		data["points"] = [p for p in data.get("points") or [] if (p.get("heading") or "").strip()]
		if len(data["points"]) < MIN_KEY_IDEAS:
			frappe.throw(
				_("A lesson with Lumi needs at least {0} key ideas.").format(MIN_KEY_IDEAS),
				title=_("Too Few Key Ideas"),
			)
		if len(data["points"]) > MAX_KEY_IDEAS:
			frappe.throw(
				_("A lesson with Lumi holds at most {0} key ideas.").format(MAX_KEY_IDEAS),
				title=_("Too Many Key Ideas"),
			)
	doc = frappe.get_doc("Course Lesson", lesson)
	content = json.loads(doc.content or "{}")
	for block in content.get("blocks") or []:
		if block.get("type") == kind:
			block["data"] = data
			break
	doc.content = json.dumps(content, ensure_ascii=False)
	if title and title.strip():
		doc.title = title.strip()
	doc.save()
	telemetry.ai_plan_lesson_edited(kind)


def remove_lesson(lesson: str) -> None:
	"""Take a lesson out of the plan, with the quiz drafted for it when nobody has taken it, and its
	minutes off the course's estimate. Finish stays: every course ends with it."""
	course, chapter = frappe.db.get_value("Course Lesson", lesson, ["course", "chapter"])
	outline = learner.Outline(course)
	if outline.finish() == lesson:
		frappe.throw(
			_("Every course ends with Finish, so it cannot be removed."), title=_("Cannot Remove Lesson")
		)
	quiz = outline.quiz(lesson)
	drafted = quiz if quiz in course_plan.drafted_quizzes(course) else None
	estimate = cint(frappe.db.get_value("LMS Course", course, "estimated_minutes"))
	minutes = cint(outline.block(lesson)[1].get("minutes"))
	# The plan's check, taken or not: a taken quiz stays, but its minutes leave the estimate.
	if course_plan.plan_kind(outline, lesson) == "quiz" and not minutes:
		# A check's block keeps no minutes: it has what the plan's other lessons leave of the estimate.
		others = sum(
			cint(outline.block(row.name)[1].get("minutes")) for row in outline.lessons if row.name != lesson
		)
		minutes = max(0, estimate - others)
	kind = "quiz" if quiz else (learner.lesson_kind(lesson) or "lesson")
	remove_lesson_from_chapter(lesson, chapter)
	telemetry.ai_plan_lesson_removed(kind)
	if drafted:
		delete_quiz(drafted)
	if minutes:
		frappe.db.set_value("LMS Course", course, "estimated_minutes", max(0, estimate - minutes))


def save_check(lesson: str, title: str, questions: int) -> None:
	"""Rename a check and set how many of its bank's questions each learner gets. The course keeps
	the number, so a rebuilt plan asks as many."""
	course = frappe.db.get_value("Course Lesson", lesson, "course")
	quiz = learner.Outline(course).quiz(lesson)
	if not quiz:
		frappe.throw(_("This lesson has no check."), title=_("Questions in the Check"))
	bank = frappe.db.count("LMS Quiz Question", {"parent": quiz})
	if not 1 <= questions <= bank:
		frappe.throw(_("Pick between 1 and {0} questions.").format(bank), title=_("Questions in the Check"))
	frappe.db.set_value("Course Lesson", lesson, "title", title)
	doc = frappe.get_doc("LMS Quiz", quiz)
	# At the bank's size the limit is off: everyone gets every question.
	doc.limit_questions_to = questions if questions < bank else 0
	# Saved as a document, so the quiz's total marks follow the new number. A quiz the plan drafted
	# for this course belongs to the system; any other quiz is saved as the caller may.
	drafted = doc.drafted_for_course == course
	# nosemgrep: lms-unjustified-ignore-permissions - only a quiz drafted for this course, whose builder the caller is
	doc.save(ignore_permissions=drafted)
	frappe.db.set_value("LMS Course", course, "check_questions", questions)
	telemetry.ai_plan_lesson_edited("quiz")
	# An attempt opened under the old number would be held to a pick of the wrong size.
	quiz_pick.forget(quiz)


def plan_lessons(course: str) -> list[dict]:
	"""The Overview tab's lessons: each with its kind, its block and, for a check, its quiz's
	numbers. A lesson the author added is kind lesson and own, whatever it holds: the Content tab
	changes it, and a rebuild keeps it."""
	rows = []
	outline = learner.Outline(course)
	for lesson in outline.lessons:
		made = course_plan.plan_kind(outline, lesson.name)
		kind = made if made in learner.AI_KINDS else None
		quiz = outline.quiz(lesson.name) if made == "quiz" else None
		row = {
			"name": lesson.name,
			"title": lesson.title,
			"number": lesson.number,
			"course": course,
			"kind": made or "lesson",
		}
		if not made:
			row["own"] = True
			row["video"] = get_lesson_icon(None, lesson.content) == "icon-youtube"
		if kind:
			row["data"] = outline.block(lesson.name, kind)[1]
		if quiz:
			details = frappe.db.get_value(
				"LMS Quiz", quiz, ["title", "passing_percentage", "limit_questions_to"], as_dict=True
			)
			total = frappe.db.count("LMS Quiz Question", {"parent": quiz})
			row["quiz"] = {
				"name": quiz,
				"questions": cint(details.limit_questions_to) or total,
				"bank": total,
				"passing_percentage": details.passing_percentage,
			}
		rows.append(row)
	return rows
