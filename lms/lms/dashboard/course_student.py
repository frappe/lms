"""One student's page in the course dashboard."""

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_datetime, now_datetime
from pypika import functions as fn

from lms.lms.certificates.issuing import get_latest_certificate, issue_completion_certificate
from lms.lms.dashboard.common import INACTIVE_AFTER_DAYS
from lms.lms.dashboard.course_members import (
	check_dashboard_access,
	course_lesson_names,
	course_student_row,
	course_students_query,
	get_scored_members,
)
from lms.lms.dashboard.reminders import reminder_member, send_reminder
from lms.lms.dashboard.results import course_lessons, get_quiz_attempts, lesson_assessment_results


@frappe.whitelist(methods=["GET"])
def get_course_student_detail(course: str, enrollment: str) -> dict:
	"""One student's progress in the course: lessons by chapter with their quiz and assignment
	results, the lesson up next, the certificate and recent activity."""
	check_dashboard_access(course)

	lessons = course_lesson_names(course)
	query, fields, Enrollment = course_students_query(course, lessons, None, None)
	rows = query.select(*fields).where(Enrollment.name == enrollment).run(as_dict=True)
	if not rows:
		frappe.throw(_("This student is not enrolled in this course."), frappe.DoesNotExistError)
	student = course_student_row(rows[0], len(lessons), get_scored_members(course))
	member = rows[0].member

	chapters = _course_outline(course, member)
	flat = [lesson for chapter in chapters for lesson in chapter["lessons"]]
	up_next = next(
		(
			{"chapter": chapter["title"], "chapter_number": chapter["number"], **lesson}
			for chapter in chapters
			for lesson in chapter["lessons"]
			if not lesson["completed"]
		),
		None,
	)
	results = [result for lesson in flat for result in lesson["assessments"]]
	quizzes = [result for result in results if result["type"] == "quiz" and result["attempts"]]
	assignments = [result for result in results if result["type"] == "assignment"]
	certificate = (
		frappe.db.get_value("LMS Certificate", student["certificate"], ["name", "issue_date"], as_dict=True)
		if student["certificate"]
		else None
	)
	idle_since = add_days(now_datetime(), -INACTIVE_AFTER_DAYS)
	return {
		**student,
		"inactive": student["stage"] == "in_progress"
		and bool(student["last_active"])
		and get_datetime(student["last_active"]) < idle_since,
		"chapters": chapters,
		"up_next": up_next,
		"quizzes": {
			"attempted": len(quizzes),
			"passed": sum(1 for result in quizzes if result["status"] == "passed"),
			"average": flt(sum(result["score"] for result in quizzes) / len(quizzes), 1) if quizzes else None,
		},
		"assignments": {
			"total": len(assignments),
			**{
				status: sum(1 for result in assignments if result["status"] == status)
				for status in ("passed", "to_review", "failed", "not_attempted")
			},
		},
		"certificate_detail": certificate,
		"certification_enabled": bool(frappe.db.get_value("LMS Course", course, "enable_certification")),
		"activity": _course_student_activity(student, flat, certificate, get_quiz_attempts(quizzes, member)),
	}


def _course_outline(course: str, member: str) -> list[dict]:
	"""The course's chapters and lessons in order, each lesson with whether the member completed
	it and their result on the quizzes and assignments it holds."""
	Progress = frappe.qb.DocType("LMS Course Progress")
	rows = course_lessons([course])
	completed = dict(
		frappe.qb.from_(Progress)
		.select(Progress.lesson, fn.Max(Progress.modified))
		.where((Progress.member == member) & (Progress.course == course) & (Progress.status == "Complete"))
		.groupby(Progress.lesson)
		.run()
	)
	assessments = lesson_assessment_results([row.lesson for row in rows], member)

	chapters = {}
	for row in rows:
		chapter = chapters.setdefault(
			row.chapter,
			{"title": row.chapter_title, "number": len(chapters) + 1, "lessons": []},
		)
		chapter["lessons"].append(
			{
				"name": row.lesson,
				"title": row.lesson_title or row.lesson,
				"number": f"{chapter['number']}.{len(chapter['lessons']) + 1}",
				"completed": row.lesson in completed,
				"completed_at": completed.get(row.lesson),
				"assessments": assessments.get(row.lesson, []),
			}
		)
	return list(chapters.values())


COURSE_ACTIVITY_LIMIT = 20


def _course_student_activity(
	student: dict, lessons: list[dict], certificate: frappe._dict | None, quiz_attempts: list[dict]
) -> list[dict]:
	"""The member's latest lessons, quiz attempts and assignments in the course, newest first, with
	the certificate at the top and the enrollment at the end."""
	events = [
		{
			"kind": "lesson_completed",
			"title": lesson["title"],
			"number": lesson["number"],
			"at": lesson["completed_at"],
		}
		for lesson in lessons
		if lesson["completed_at"]
	]
	events += quiz_attempts
	events += [
		{
			"kind": f"assignment_{result['status']}",
			"title": result["title"],
			"score": None,
			"attempts": result["attempts"],
			"at": result["at"],
		}
		for lesson in lessons
		for result in lesson["assessments"]
		if result["type"] == "assignment" and result["at"]
	]
	if certificate and certificate.issue_date:
		events.append(
			{"kind": "certified", "title": certificate.name, "at": get_datetime(certificate.issue_date)}
		)
	events = sorted(events, key=lambda event: get_datetime(event["at"]), reverse=True)
	return [
		*events[:COURSE_ACTIVITY_LIMIT],
		{"kind": "enrolled", "title": None, "at": student["enrolled_on"]},
	]


@frappe.whitelist(methods=["POST"])
def send_course_reminder(course: str, enrollment: str) -> dict:
	"""Email one student of the course a nudge back to the lesson up next."""
	check_dashboard_access(course)
	member = reminder_member(
		"LMS Enrollment", enrollment, "course", course, _("This student is not enrolled in this course.")
	)
	up_next = next(
		(
			lesson["title"]
			for chapter in _course_outline(course, member)
			for lesson in chapter["lessons"]
			if not lesson["completed"]
		),
		None,
	)
	title = frappe.db.get_value("LMS Course", course, "title")
	return send_reminder("LMS Enrollment", enrollment, member, title, f"courses/{course}", up_next)


@frappe.whitelist(methods=["POST"])
def issue_course_certificate(course: str, enrollment: str) -> dict:
	"""Certify a student of the course who has completed every lesson."""
	check_dashboard_access(course)
	member = frappe.db.get_value("LMS Enrollment", {"name": enrollment, "course": course}, "member")
	if not member:
		frappe.throw(_("This student is not enrolled in this course."), frappe.DoesNotExistError)
	# Same course lock as the student's create_certificate, so a staff issue and a
	# self-claim (or two quick clicks) serialize and the second sees the first.
	frappe.db.get_value("LMS Course", course, "name", for_update=True)
	if get_latest_certificate(member, course, for_update=True):
		frappe.throw(
			_("This student already has a certificate for this course."), title=_("Already certified")
		)
	certificate = issue_completion_certificate(course, member)
	return {"name": certificate.name, "course": course}
