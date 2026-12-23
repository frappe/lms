"""One student's page in the batch dashboard."""

from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime
from pypika import functions as fn

from lms.lms.dashboard.batch_context import batch_dashboard_context, isin
from lms.lms.dashboard.batch_members import (
	batch_student_row,
	batch_students_query,
	course_progress_by_member,
)
from lms.lms.dashboard.results import (
	course_lessons,
	get_quiz_attempts,
	lesson_assessment_results,
	member_results,
)


@frappe.whitelist(methods=["GET"])
def get_batch_student_detail(batch: str, enrollment: str) -> dict:
	"""One student's progress in the batch: courses by chapter, classes, assessments, evaluation,
	recent activity and feedback."""
	context = batch_dashboard_context(batch)
	query, fields, Enrollment = batch_students_query(context, None, None)
	row = query.select(*fields).where(Enrollment.name == enrollment).run(as_dict=True)
	if not row:
		frappe.throw(_("This student is not enrolled in this batch."), frappe.DoesNotExistError)
	row = row[0]
	member = row.member
	progress = course_progress_by_member(context, [member])
	student = batch_student_row(row, context, progress)
	lessons = course_lessons(context.course_names)
	courses = _student_course_outline(context, member, lessons, progress)
	classes = _student_classes(context, member)
	assessments = _student_assessments(context, member)
	course_assessments = _student_course_assessments(context, lessons, member)
	quiz_attempts = get_quiz_attempts(
		[row for row in (*assessments, *course_assessments) if row["type"] == "quiz"], member
	)
	evaluation = _student_evaluation(context.name, member)
	feedback = frappe.db.get_value(
		"LMS Batch Feedback",
		{"batch": context.name, "member": member},
		["content", "instructors", "value", "feedback"],
		as_dict=True,
	)
	return {
		**student,
		"courses": courses,
		"classes": classes,
		"assessments": assessments,
		"course_assessments": course_assessments,
		"evaluation_detail": evaluation,
		"activity": _student_activity(
			student, courses, classes, [*assessments, *course_assessments], quiz_attempts, evaluation
		),
		"feedback": {
			"rating": _average_stars(feedback.content, feedback.instructors, feedback.value),
			"text": feedback.feedback,
		}
		if feedback
		else None,
	}


def _average_stars(*ratings: float | None) -> float | None:
	"""Mean of the given 0-1 ratings in stars; a blank (0) rating is left out, as in feedback summaries."""
	rated = [flt(rating) for rating in ratings if flt(rating)]
	return flt(sum(rated) / len(rated) * 5, 1) if rated else None


def _student_course_outline(
	context: frappe._dict, member: str, lessons: list[frappe._dict], progress: dict
) -> list[dict]:
	"""Each batch course's chapters with the lessons the member has completed, and the lesson up next."""
	Progress = frappe.qb.DocType("LMS Course Progress")
	completions = (
		frappe.qb.from_(Progress)
		.select(Progress.course, Progress.lesson, fn.Max(Progress.modified))
		.where(
			(Progress.member == member)
			& (Progress.status == "Complete")
			& isin(Progress.course, context.course_names)
		)
		.groupby(Progress.course, Progress.lesson)
		.run()
	)
	done: dict[str, dict] = {}
	for course, lesson, at in completions:
		done.setdefault(course, {})[lesson] = at
	lessons_by_course = {}
	for lesson in lessons:
		lessons_by_course.setdefault(lesson.course, []).append(lesson)
	return [
		_course_outline_entry(
			course,
			lessons_by_course.get(course.course, []),
			done.get(course.course, {}),
			flt(progress.get((member, course.course))),
		)
		for course in context.courses
	]


def _course_outline_entry(
	course: frappe._dict, lessons: list[frappe._dict], done: dict, progress: float
) -> dict:
	chapters, up_next = {}, None
	for lesson in lessons:
		chapter = chapters.setdefault(
			lesson.chapter, {"title": lesson.chapter_title, "lessons": 0, "completed": 0}
		)
		chapter["lessons"] += 1
		if lesson.lesson in done:
			chapter["completed"] += 1
		elif up_next is None:
			up_next = {
				"chapter": lesson.chapter_title,
				"lesson": lesson.lesson_title,
				"number": chapter["lessons"],
				"of": None,
				"chapter_key": lesson.chapter,
			}
	if up_next:
		up_next["of"] = chapters[up_next.pop("chapter_key")]["lessons"]
	total = sum(chapter["lessons"] for chapter in chapters.values())
	completed = sum(chapter["completed"] for chapter in chapters.values())
	return {
		"course": course.course,
		"title": course.title or course.course,
		"progress": progress,
		"lessons": total,
		"completed": completed,
		"up_next": up_next if completed else None,
		"finished_at": max(done.values()) if total and completed >= total else None,
		"chapters": list(chapters.values()),
	}


def _student_classes(context: frappe._dict, member: str) -> list[dict]:
	"""Every batch class, oldest first, as attended, missed or upcoming for the member."""
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	rows = (
		frappe.qb.from_(Participant)
		.select(
			Participant.live_class,
			fn.Sum(fn.Coalesce(Participant.duration, 0)).as_("minutes"),
			fn.Min(Participant.joined_at).as_("joined_at"),
		)
		.where(
			(Participant.member == member)
			& isin(Participant.live_class, [row.name for row in context.classes])
		)
		.groupby(Participant.live_class)
		.run(as_dict=True)
	)
	joined = {row.live_class: row for row in rows}
	classes = []
	for row in context.classes:
		held = row.name in context.held
		attended = joined.get(row.name)
		status = "upcoming" if not held else "attended" if attended else "missed"
		classes.append(
			{
				"name": row.name,
				"title": row.title,
				"date": row.date,
				"time": row.time,
				"status": status,
				"minutes": cint(attended.minutes) if attended else None,
				"joined_at": attended.joined_at if attended else None,
			}
		)
	return classes


def _student_assessments(context: frappe._dict, member: str) -> list[dict]:
	"""The member's result on each of the batch's quizzes, assignments and exercises."""
	return list(member_results(context.quizzes, context.assignments, context.exercises, member).values())


def _student_course_assessments(
	context: frappe._dict, lessons: list[frappe._dict], member: str
) -> list[dict]:
	"""The member's result on each quiz, assignment and exercise in the batch's course lessons, once
	each and in course order, leaving out those the batch assesses itself."""
	results = lesson_assessment_results([lesson.lesson for lesson in lessons], member)
	seen = {("quiz", name) for name in context.quizzes}
	seen.update(("assignment", name) for name in context.assignments)
	seen.update(("exercise", name) for name in context.exercises)
	rows = []
	for course in context.courses:
		for lesson in lessons:
			if lesson.course != course.course:
				continue
			for result in results.get(lesson.lesson, []):
				key = (result["type"], result["name"])
				if key in seen:
					continue
				seen.add(key)
				rows.append(
					{**result, "course": course.course, "course_title": course.title or course.course}
				)
	return rows


def _student_evaluation(batch: str, member: str) -> dict:
	"""The member's latest evaluation request, evaluation and certificate in the batch."""
	request = frappe.db.get_value(
		"LMS Certificate Request",
		{"batch_name": batch, "member": member, "status": ["!=", "Cancelled"]},
		["date", "start_time", "status", "evaluator_name", "course_title", "creation"],
		as_dict=True,
		order_by="date desc, start_time desc",
	)
	result = frappe.db.get_value(
		"LMS Certificate Evaluation",
		{"batch_name": batch, "member": member, "status": ["in", ["Pass", "Fail"]]},
		["status", "date", "evaluator_name"],
		as_dict=True,
		order_by="date desc",
	)
	certificate = frappe.db.get_value(
		"LMS Certificate",
		{"batch_name": batch, "member": member},
		["name", "course", "issue_date"],
		as_dict=True,
		order_by="issue_date desc",
	)
	return {"request": request, "result": result, "certificate": certificate}


ACTIVITY_LIMIT = 10


def _student_activity(
	student: dict[str, Any],
	courses: list[dict[str, Any]],
	classes: list,
	assessments: list[dict[str, Any]],
	quiz_attempts: list,
	evaluation: dict[str, Any],
) -> list[dict]:
	"""The member's latest events in the batch, each quiz attempt among them, newest first, ending
	with when they joined."""
	events = [
		*_class_events(classes),
		*_assessment_events(assessments),
		*quiz_attempts,
		*(
			{"kind": "course_completed", "title": course["title"], "at": course["finished_at"]}
			for course in courses
			if course["finished_at"]
		),
		*_evaluation_events(evaluation),
	]
	events = sorted(
		(event for event in events if event["at"]), key=lambda event: get_datetime(event["at"]), reverse=True
	)
	return [*events[:ACTIVITY_LIMIT], {"kind": "joined", "title": None, "at": student["enrolled_on"]}]


def _class_events(classes: list) -> list[dict]:
	return [
		{"kind": cls["status"], "title": cls["title"], "at": cls["joined_at"] or get_datetime(cls["date"])}
		for cls in classes
		if cls["status"] != "upcoming"
	]


def _assessment_events(assessments: list[dict[str, Any]]) -> list[dict]:
	"""Quizzes are left out: each attempt is an event of its own."""
	return [
		{
			"kind": f"{row['type']}_{row['status']}",
			"title": row["title"],
			"score": row["score"],
			"at": row["at"],
		}
		for row in assessments
		if row["type"] != "quiz" and row["at"]
	]


def _evaluation_events(evaluation: dict[str, Any]) -> list[dict]:
	request, result, certificate = evaluation["request"], evaluation["result"], evaluation["certificate"]
	events = []
	if request:
		events.append(
			{
				"kind": "evaluation_requested",
				"title": request.course_title,
				"date": request.date,
				"at": request.creation,
			}
		)
	if result:
		events.append(
			{"kind": f"evaluation_{result.status.lower()}", "title": None, "at": get_datetime(result.date)}
		)
	if certificate and certificate.issue_date:
		events.append(
			{"kind": "certified", "title": certificate.name, "at": get_datetime(certificate.issue_date)}
		)
	return events
