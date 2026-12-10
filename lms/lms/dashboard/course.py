# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""The course dashboard's endpoints: stats, students, a student's progress, reviews, reminders and certificates."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Cast_
from frappe.utils import (
	add_days,
	cint,
	flt,
	get_datetime,
	getdate,
	now_datetime,
)
from pypika import functions as fn

from lms.lms.access.course import can_author_course
from lms.lms.dashboard.common import (
	DASHBOARD_STAGES,
	DELTA_WINDOW_DAYS,
	INACTIVE_AFTER_DAYS,
	STUDENT_FILTERS,
	_clamp_page,
	_count_where,
	_course_lessons,
	_lesson_assessment_results,
	_month_ago,
	_newest_first,
	_percent,
	_quiz_attempts,
	_reminder_member,
	_send_reminder,
	_trend_weeks,
	_validate_search,
	_validate_stage,
	_weekly_counts,
	_windowed_counts,
)
from lms.lms.dashboard.course_members import (
	ACTIVE_WINDOW_DAYS,
	_activity_events,
	_check_dashboard_access,
	_course_has_evaluation,
	_course_lesson_names,
	_course_students_query,
	_enrollment_facts,
	_scored,
	_stage_condition,
	_student_row,
)
from lms.lms.doctype.lms_certificate.lms_certificate import (
	get_latest_certificate,
	issue_completion_certificate,
)
from lms.lms.doctype.lms_course_review.lms_course_review import course_review_rows, course_review_summary
from lms.lms.feedback import validate_feedback_page
from lms.lms.student_view import learner_condition


def _ai_course_scores(course: str) -> dict:
	"""A course built with AI: its learners' average score and how many passed."""
	if not frappe.db.get_value("LMS Course", course, "built_with_ai"):
		return {}
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	rows = (
		frappe.qb.from_(Enrollment)
		.select(Enrollment.member, Enrollment.score, Enrollment.passed_on)
		.where((Enrollment.course == course) & learner_condition(Enrollment))
		.run(as_dict=True)
	)
	from lms.lms.ai.course_learning import scored_members

	members = scored_members(course)
	scored = [flt(row.score) for row in rows if row.member in members]
	return {
		"average_score": round(sum(scored) / len(scored)) if scored else None,
		"passed": sum(1 for row in rows if row.passed_on),
	}


@frappe.whitelist(methods=["GET"])
def get_course_dashboard_stats(course: str) -> dict:
	"""Enrollment, stage, funnel, activity and content counts for the course dashboard."""
	_check_dashboard_access(course)

	lessons = _course_lesson_names(course)
	now = now_datetime()
	weeks = _trend_weeks(now)
	# The end of each trend week (this week's is now), then the same moment a month ago.
	checkpoints = [
		*(min(get_datetime(str(week + timedelta(weeks=1))), now) for week in weeks),
		_month_ago(now),
	]
	summary = _enrollment_summary(course, lessons, now, checkpoints)
	stages = {stage: cint(summary[stage]) for stage in DASHBOARD_STAGES}
	enrolled = cint(summary.enrolled)
	completion = [
		_percent(summary[f"finished_by_{index}"], summary[f"enrolled_by_{index}"])
		for index in range(len(checkpoints))
	]
	weekly = _weekly_trends(course, lessons, weeks)
	active_windows = weekly.pop("active_windows")
	certificate_windows = weekly.pop("certificate_windows")

	return {
		**_ai_course_scores(course),
		"enrolled": enrolled,
		"completed": cint(summary.finished),
		"certified": stages["certified"],
		"active_7d": cint(summary.active_7d),
		"total_lessons": len(lessons),
		"feedback": course_review_summary(course),
		"stages": stages,
		"funnel": {
			"enrolled": enrolled,
			"started": cint(summary.started),
			"halfway": cint(summary.halfway),
			"finished": cint(summary.finished),
			"evaluation_requested": cint(summary.evaluation_requested),
			"certified": stages["certified"],
		},
		# Certification by evaluation adds the request step between finishing and
		# the certificate; a course without it issues the certificate on finishing.
		"has_evaluation": _course_has_evaluation(course),
		"deltas": {
			"enrollments": {
				"current": cint(summary.enrolled_last_window),
				"previous": cint(summary.enrolled_previous_window),
			},
			"active": active_windows,
			"certificates": certificate_windows,
			"completion_rate": {"current": _percent(summary.finished, enrolled), "previous": completion[-1]},
		},
		"weekly": {**weekly, "completion_rate": completion[:-1]},
	}


@frappe.whitelist(methods=["GET"])
def get_course_review_list(
	course: str, low_only: bool = False, start: int = 0, page_length: int = 20
) -> list:
	"""A page of a course's reviews, newest first. `page_length=0` returns every row."""
	validate_feedback_page(low_only, start, page_length)
	_check_dashboard_access(course)
	return course_review_rows(course, low_only=low_only, start=start, page_length=page_length)


@frappe.whitelist(methods=["GET"])
def get_course_students(
	course: str,
	stage: str | None = None,
	search: str | None = None,
	start: int = 0,
	page_length: int = 20,
) -> dict:
	"""One page of the course's enrolled students, newest enrollment first."""
	_check_dashboard_access(course)
	stage = _validate_stage(stage)
	search = _validate_search(search)
	start, page_length = _clamp_page(start, page_length)

	lessons = _course_lesson_names(course)
	query, fields, Enrollment = _course_students_query(course, lessons, stage, search)
	total = query.select(fn.Count(Enrollment.name)).run()[0][0]
	rows = _newest_first(query.select(*fields), Enrollment).limit(page_length).offset(start).run(as_dict=True)
	scored = _scored(course)
	return {
		"total": cint(total),
		"rows": [_student_row(row, len(lessons), scored) for row in rows],
	}


@frappe.whitelist(methods=["GET"])
def get_course_student_detail(course: str, enrollment: str) -> dict:
	"""One student's progress in the course: lessons by chapter with their quiz and assignment
	results, the lesson up next, the certificate and recent activity."""
	_check_dashboard_access(course)

	lessons = _course_lesson_names(course)
	query, fields, Enrollment = _course_students_query(course, lessons, None, None)
	rows = query.select(*fields).where(Enrollment.name == enrollment).run(as_dict=True)
	if not rows:
		frappe.throw(_("This student is not enrolled in this course."), frappe.DoesNotExistError)
	student = _student_row(rows[0], len(lessons), _scored(course))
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
		"activity": _course_student_activity(student, flat, certificate, _quiz_attempts(quizzes, member)),
	}


def _course_outline(course: str, member: str) -> list[dict]:
	"""The course's chapters and lessons in order, each lesson with whether the member completed
	it and their result on the quizzes and assignments it holds."""
	Progress = frappe.qb.DocType("LMS Course Progress")
	rows = _course_lessons([course])
	completed = dict(
		frappe.qb.from_(Progress)
		.select(Progress.lesson, fn.Max(Progress.modified))
		.where((Progress.member == member) & (Progress.course == course) & (Progress.status == "Complete"))
		.groupby(Progress.lesson)
		.run()
	)
	assessments = _lesson_assessment_results([row.lesson for row in rows], member)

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
	student: dict, lessons: list[dict], certificate, quiz_attempts: list[dict]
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


def _enrollment_summary(course: str, lessons: list[str], now, checkpoints: list) -> frappe._dict:
	query, facts = _enrollment_facts(course, lessons)
	enrolled_on = facts.enrollment.creation
	window_start = add_days(now, -DELTA_WINDOW_DAYS)
	previous_window_start = add_days(now, -2 * DELTA_WINDOW_DAYS)

	return query.select(
		fn.Count(facts.enrollment.name).as_("enrolled"),
		*(_count_where(_stage_condition(key, facts, now)).as_(key) for key in STUDENT_FILTERS),
		_count_where(facts.last_active >= add_days(now, -ACTIVE_WINDOW_DAYS)).as_("active_7d"),
		_count_where(enrolled_on >= window_start).as_("enrolled_last_window"),
		_count_where((enrolled_on >= previous_window_start) & (enrolled_on < window_start)).as_(
			"enrolled_previous_window"
		),
		*(_count_where(enrolled_on < at).as_(f"enrolled_by_{index}") for index, at in enumerate(checkpoints)),
		*(
			_count_where(facts.finished_at < at).as_(f"finished_by_{index}")
			for index, at in enumerate(checkpoints)
		),
	).run(as_dict=True)[0]


def _weekly_trends(course: str, lessons: list[str], weeks: list) -> dict:
	now = now_datetime()
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	Certificate = frappe.qb.DocType("LMS Certificate")
	Progress = frappe.qb.DocType("LMS Course Progress")
	# The trend weeks and the two delta windows are all this reads of the activity.
	events = _activity_events(course, since=min(weeks[0], getdate(add_days(now, -2 * DELTA_WINDOW_DAYS))))

	lessons_completed = [0] * len(weeks)
	if lessons:
		completions = (
			frappe.qb.from_(Progress)
			.join(Enrollment)
			.on(
				(Enrollment.member == Progress.member)
				& (Enrollment.course == Progress.course)
				& learner_condition(Enrollment)
			)
			.where(
				(Progress.course == course) & (Progress.status == "Complete") & Progress.lesson.isin(lessons)
			)
		)
		lessons_completed = _weekly_counts(completions, Progress.creation, weeks)

	active_members = (
		frappe.qb.from_(events)
		.join(Enrollment)
		.on(Enrollment.member == events.member)
		.where((Enrollment.course == course) & learner_condition(Enrollment))
	)
	certificates = frappe.qb.from_(Certificate).where(Certificate.course == course)
	return {
		"weeks": [str(week) for week in weeks],
		"enrollments": _weekly_counts(
			frappe.qb.from_(Enrollment).where((Enrollment.course == course) & learner_condition(Enrollment)),
			Enrollment.creation,
			weeks,
		),
		"lessons_completed": lessons_completed,
		"certificates": _weekly_counts(certificates, Certificate.issue_date, weeks),
		"active": _weekly_counts(active_members, events.at, weeks, fn.Count(events.member).distinct()),
		"active_windows": _windowed_counts(
			active_members,
			events.at,
			lambda condition: fn.Count(Case().when(condition, events.member)).distinct(),
			now,
		),
		"certificate_windows": _windowed_counts(
			certificates, Certificate.issue_date, _count_where, getdate(now)
		),
	}


@frappe.whitelist(methods=["POST"])
def send_course_reminder(course: str, enrollment: str) -> dict:
	"""Email one student of the course a nudge back to the lesson up next."""
	_check_dashboard_access(course)
	member = _reminder_member(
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
	return _send_reminder("LMS Enrollment", enrollment, member, title, f"courses/{course}", up_next)


@frappe.whitelist(methods=["POST"])
def issue_course_certificate(course: str, enrollment: str) -> dict:
	"""Certify a student of the course who has completed every lesson."""
	_check_dashboard_access(course)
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


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_lesson_completion_stats(course: str) -> list[dict]:
	"""Per lesson, how many learners completed it and their average watch time, for the course's authors."""
	if not can_author_course(course):
		frappe.throw(
			_("You do not have permission to access lesson completion stats."), frappe.PermissionError
		)

	CourseProgress = frappe.qb.DocType("LMS Course Progress")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	Lesson = frappe.qb.DocType("Course Lesson")

	rows = (
		frappe.qb.from_(LessonReference)
		.join(ChapterReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.join(Lesson)
		.on(LessonReference.lesson == Lesson.name)
		.left_join(CourseProgress)
		.on(
			(CourseProgress.lesson == LessonReference.lesson)
			& (CourseProgress.course == course)
			& (CourseProgress.status == "Complete")
		)
		.select(
			LessonReference.idx,
			ChapterReference.idx.as_("chapter_idx"),
			CourseProgress.lesson,
			Lesson.title,
			Lesson.name.as_("lesson_name"),
			fn.Count(CourseProgress.name).as_("completion_count"),
		)
		.where(ChapterReference.parent == course)
		.groupby(LessonReference.lesson)
		.orderby(ChapterReference.idx, LessonReference.idx)
		.run(as_dict=True)
	)

	watch_seconds = _average_watch_seconds(course)
	for row in rows:
		row.watch_seconds = watch_seconds.get(row.lesson_name)
	return rows


def _average_watch_seconds(course: str) -> dict:
	"""Seconds of video a student who watched the lesson watched in it, on average.

	A lesson can hold several videos, so each student's time is summed first."""
	Watch = frappe.qb.DocType("LMS Video Watch Duration")
	per_member = (
		frappe.qb.from_(Watch)
		.select(
			Watch.lesson,
			fn.Sum(Cast_(Watch.watch_time, "DECIMAL(12,2)")).as_("seconds"),
		)
		.where(Watch.course == course)
		.groupby(Watch.lesson, Watch.member)
		.as_("per_member")
	)
	return {
		lesson: round(flt(seconds))
		for lesson, seconds in frappe.qb.from_(per_member)
		.select(per_member.lesson, fn.Avg(per_member.seconds))
		.groupby(per_member.lesson)
		.run()
	}
