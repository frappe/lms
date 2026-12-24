# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""The course dashboard's endpoints: stats, students, a student's progress, reviews, reminders and certificates."""

import datetime
from datetime import date, timedelta
from typing import Any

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
from pypika.queries import QueryBuilder

from lms.lms.access.course import can_edit_course
from lms.lms.ai.course_learning import scored_members
from lms.lms.dashboard.common import (
	DASHBOARD_STAGES,
	DELTA_WINDOW_DAYS,
	STUDENT_FILTERS,
	clamp_page,
	count_where,
	month_ago,
	newest_first,
	percent,
	trend_weeks,
	validate_search,
	validate_stage,
	weekly_counts,
	windowed_counts,
)
from lms.lms.dashboard.course_members import (
	ACTIVE_WINDOW_DAYS,
	activity_events,
	check_dashboard_access,
	course_has_evaluation,
	course_lesson_names,
	course_student_row,
	course_students_query,
	enrollment_facts,
	get_scored_members,
	student_conditions,
)
from lms.lms.doctype.lms_course_review.lms_course_review import course_review_rows, course_review_summary
from lms.lms.feedback import validate_feedback_page
from lms.lms.student_view import course_previewers, learner_condition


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

	members = scored_members(course)
	scored = [flt(row.score) for row in rows if row.member in members]
	return {
		"average_score": round(sum(scored) / len(scored)) if scored else None,
		"passed": sum(1 for row in rows if row.passed_on),
	}


@frappe.whitelist(methods=["GET"])
def get_course_dashboard_stats(course: str) -> dict:
	"""Enrollment, stage, funnel, activity and content counts for the course dashboard."""
	check_dashboard_access(course)

	lessons = course_lesson_names(course)
	now = now_datetime()
	weeks = trend_weeks(now)
	# The end of each trend week (this week's is now), then the same moment a month ago.
	checkpoints = [
		*(min(get_datetime(str(week + timedelta(weeks=1))), now) for week in weeks),
		month_ago(now),
	]
	summary = _enrollment_summary(course, lessons, now, checkpoints)
	stages = {stage: cint(summary[stage]) for stage in DASHBOARD_STAGES}
	completion = [
		percent(summary[f"finished_by_{index}"], summary[f"enrolled_by_{index}"])
		for index in range(len(checkpoints))
	]
	weekly = _weekly_trends(course, lessons, weeks)
	return {
		**_ai_course_scores(course),
		"enrolled": cint(summary.enrolled),
		"completed": cint(summary.finished),
		"certified": stages["certified"],
		"active_7d": cint(summary.active_7d),
		"total_lessons": len(lessons),
		"feedback": course_review_summary(course),
		"stages": stages,
		"funnel": {
			**{key: cint(summary[key]) for key in ("started", "halfway", "finished", "evaluation_requested")},
			"enrolled": cint(summary.enrolled),
			"certified": stages["certified"],
		},
		# Certification by evaluation adds the request step between finishing and
		# the certificate; a course without it issues the certificate on finishing.
		"has_evaluation": course_has_evaluation(course),
		"deltas": _deltas(course, summary, completion[-1], weeks[0], now),
		"weekly": {**weekly, "completion_rate": completion[:-1]},
	}


def _deltas(
	course: str, summary: frappe._dict, previous_completion: float | None, since: date, now: datetime.datetime
) -> dict:
	"""How enrollments, activity, certificates and the completion rate moved over the last month."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	events, active_members = _active_members(course, since)
	return {
		"enrollments": {
			"current": cint(summary.enrolled_last_window),
			"previous": cint(summary.enrolled_previous_window),
		},
		"active": windowed_counts(
			active_members,
			events.at,
			lambda condition: fn.Count(Case().when(condition, events.member)).distinct(),
			now,
		),
		"certificates": windowed_counts(
			_certificates(course), Certificate.issue_date, count_where, getdate(now)
		),
		"completion_rate": {
			"current": percent(summary.finished, summary.enrolled),
			"previous": previous_completion,
		},
	}


@frappe.whitelist(methods=["GET"])
def get_course_review_list(
	course: str, low_only: bool = False, start: int = 0, page_length: int = 20
) -> list:
	"""A page of a course's reviews, newest first. `page_length=0` returns every row."""
	validate_feedback_page(low_only, start, page_length)
	check_dashboard_access(course)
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
	check_dashboard_access(course)
	stage = validate_stage(stage)
	search = validate_search(search)
	start, page_length = clamp_page(start, page_length)

	lessons = course_lesson_names(course)
	query, fields, Enrollment = course_students_query(course, lessons, stage, search)
	total = query.select(fn.Count(Enrollment.name)).run()[0][0]
	rows = newest_first(query.select(*fields), Enrollment).limit(page_length).offset(start).run(as_dict=True)
	scored = get_scored_members(course)
	return {
		"total": cint(total),
		"rows": [course_student_row(row, len(lessons), scored) for row in rows],
	}


def _enrollment_summary(
	course: str, lessons: list[str], now: datetime.datetime, checkpoints: list
) -> frappe._dict:
	query, facts = enrollment_facts(course, lessons)
	conditions = student_conditions(facts, now)
	enrolled_on = facts.enrollment.creation
	window_start = add_days(now, -DELTA_WINDOW_DAYS)
	previous_window_start = add_days(now, -2 * DELTA_WINDOW_DAYS)

	return query.select(
		fn.Count(facts.enrollment.name).as_("enrolled"),
		*(count_where(conditions[key]).as_(key) for key in STUDENT_FILTERS),
		count_where(facts.last_active >= add_days(now, -ACTIVE_WINDOW_DAYS)).as_("active_7d"),
		count_where(enrolled_on >= window_start).as_("enrolled_last_window"),
		count_where((enrolled_on >= previous_window_start) & (enrolled_on < window_start)).as_(
			"enrolled_previous_window"
		),
		*(count_where(enrolled_on < at).as_(f"enrolled_by_{index}") for index, at in enumerate(checkpoints)),
		*(
			count_where(facts.finished_at < at).as_(f"finished_by_{index}")
			for index, at in enumerate(checkpoints)
		),
	).run(as_dict=True)[0]


def _certificates(course: str) -> QueryBuilder:
	Certificate = frappe.qb.DocType("LMS Certificate")
	return frappe.qb.from_(Certificate).where(Certificate.course == course)


def _active_members(course: str, since: date) -> tuple[Any, QueryBuilder]:
	"""The course's activity events from `since`, and the learners they belong to."""
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	events = activity_events(course, since=since)
	members = (
		frappe.qb.from_(events)
		.join(Enrollment)
		.on(Enrollment.member == events.member)
		.where((Enrollment.course == course) & learner_condition(Enrollment))
	)
	return events, members


def _weekly_lessons_completed(course: str, lessons: list[str], weeks: list) -> list[int]:
	if not lessons:
		return [0] * len(weeks)
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	Progress = frappe.qb.DocType("LMS Course Progress")
	completions = (
		frappe.qb.from_(Progress)
		.join(Enrollment)
		.on(
			(Enrollment.member == Progress.member)
			& (Enrollment.course == Progress.course)
			& learner_condition(Enrollment)
		)
		.where((Progress.course == course) & (Progress.status == "Complete") & Progress.lesson.isin(lessons))
	)
	return weekly_counts(completions, Progress.creation, weeks)


def _weekly_trends(course: str, lessons: list[str], weeks: list) -> dict:
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	Certificate = frappe.qb.DocType("LMS Certificate")
	events, active_members = _active_members(course, weeks[0])
	return {
		"weeks": [str(week) for week in weeks],
		"enrollments": weekly_counts(
			frappe.qb.from_(Enrollment).where((Enrollment.course == course) & learner_condition(Enrollment)),
			Enrollment.creation,
			weeks,
		),
		"lessons_completed": _weekly_lessons_completed(course, lessons, weeks),
		"certificates": weekly_counts(_certificates(course), Certificate.issue_date, weeks),
		"active": weekly_counts(active_members, events.at, weeks, fn.Count(events.member).distinct()),
	}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_lesson_completion_stats(course: str) -> list[dict]:
	"""Per lesson, how many learners completed it and their average watch time, for the course's authors."""
	if not can_edit_course(course):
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
			& CourseProgress.member.notin(course_previewers(course))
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
		.where((Watch.course == course) & Watch.member.notin(course_previewers(course)))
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
