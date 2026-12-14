"""Whether a member passed the quizzes, assignments and exercises of a lesson."""

import frappe
from frappe.query_builder.functions import Count

from lms.lms.lessons.content import get_editorjs_blocks
from lms.lms.md import find_macros

PASSED_STATUS = {"LMS Assignment Submission": "Pass", "LMS Programming Exercise Submission": "Passed"}


def submission_meets_rule(doctype: str, filters: dict, rule: str) -> bool:
	if rule == "Passed":
		filters = {**filters, "status": PASSED_STATUS[doctype]}
	return bool(frappe.db.exists(doctype, filters))


def get_quiz_progress(
	lesson: str,
	member: str | None = None,
	rule: str | None = "Passed",
	open_ended_rule: str | None = "Passed",
) -> bool:
	"""A quiz with an open-ended question is held to `open_ended_rule`, any other to `rule`."""
	if not rule and not open_ended_rule:
		return True
	member = member or frappe.session.user
	for quiz in get_lesson_quizzes(lesson):
		if not get_valid_question_count(quiz):
			continue
		quiz_rule = open_ended_rule if is_open_ended_quiz(quiz) else rule
		if quiz_rule and not quiz_meets_rule(quiz, member, quiz_rule):
			return False
	return True


def get_lesson_quizzes(lesson: str) -> list:
	lesson_details = frappe.get_cached_value(
		"Course Lesson", lesson, ["body", "content", "quiz_id"], as_dict=True
	)
	quizzes = []

	if lesson_details.content:
		for block in get_editorjs_blocks(lesson_details.content):
			data = block.get("data") or {}
			if block.get("type") == "quiz":
				quizzes.append(data.get("quiz"))
			if block.get("type") == "upload":
				quizzes_in_video = data.get("quizzes")
				if isinstance(quizzes_in_video, list):
					for row in quizzes_in_video:
						if isinstance(row, dict):
							quizzes.append(row.get("quiz"))

	elif lesson_details.body:
		macros = find_macros(lesson_details.body)
		quizzes = [value for name, value in macros if name == "Quiz"]
		# The lesson page renders the legacy quiz_id field only beside a markdown body.
		if lesson_details.quiz_id:
			quizzes.append(lesson_details.quiz_id)

	return quizzes


def is_open_ended_quiz(quiz: str) -> bool:
	row = frappe.qb.DocType("LMS Quiz Question")
	question = frappe.qb.DocType("LMS Question")
	return bool(
		(
			frappe.qb.from_(row)
			.join(question)
			.on(question.name == row.question)
			.where((row.parent == quiz) & (row.parenttype == "LMS Quiz") & (question.type == "Open Ended"))
			.select(row.name)
			.limit(1)
		).run()
	)


def quiz_meets_rule(quiz: str, member: str, rule: str) -> bool:
	filters = {"quiz": quiz, "member": member}
	if rule == "Passed":
		passing_percentage = frappe.get_cached_value("LMS Quiz", quiz, "passing_percentage")
		filters["percentage"] = [">=", passing_percentage]
	return bool(frappe.db.exists("LMS Quiz Submission", filters))


def get_valid_question_count(quiz: str) -> int:
	"""Rows whose LMS Question still exists; the quiz page drops the rest, so a quiz
	with none cannot be submitted."""
	row = frappe.qb.DocType("LMS Quiz Question")
	question = frappe.qb.DocType("LMS Question")
	return (
		frappe.qb.from_(row)
		.join(question)
		.on(question.name == row.question)
		.where((row.parent == quiz) & (row.parenttype == "LMS Quiz"))
		.select(Count("*"))
	).run()[0][0]


def get_programming_exercise_progress(
	lesson: str, member: str | None = None, rule: str | None = "Attempted"
) -> bool:
	"""Only block content renders an exercise; no legacy body macro does."""
	if not rule:
		return True
	member = member or frappe.session.user
	content = frappe.get_cached_value("Course Lesson", lesson, "content")
	exercises = {
		(block.get("data") or {}).get("exercise")
		for block in get_editorjs_blocks(content)
		if block.get("type") == "program"
	}
	return all(
		submission_meets_rule(
			"LMS Programming Exercise Submission", {"exercise": exercise, "member": member}, rule
		)
		for exercise in exercises
		if exercise
	)


def get_assignment_progress(lesson: str, member: str | None = None, rule: str | None = "Attempted") -> bool:
	if not rule:
		return True
	member = member or frappe.session.user
	lesson_details = frappe.get_cached_value("Course Lesson", lesson, ["body", "content"], as_dict=True)
	assignments = []

	if lesson_details.content:
		for block in get_editorjs_blocks(lesson_details.content):
			if block.get("type") == "assignment":
				assignments.append((block.get("data") or {}).get("assignment"))

	elif lesson_details.body:
		macros = find_macros(lesson_details.body)
		assignments = [value for name, value in macros if name == "Assignment"]

	for assignment in assignments:
		if not submission_meets_rule(
			"LMS Assignment Submission", {"assignment": assignment, "member": member}, rule
		):
			return False
	return True
