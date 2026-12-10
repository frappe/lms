# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""The batch dashboard's endpoints: stats, students, a student's progress, attendance, reminders and analytics."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import (
	add_days,
	cint,
	flt,
	get_datetime,
	getdate,
)
from pypika import functions as fn

from lms.lms.access.batch import can_author_batch
from lms.lms.dashboard.batch_members import (
	BATCH_FILTERS,
	_batch_dashboard_context,
	_batch_members_only,
	_batch_student_row,
	_batch_students_query,
	_batch_summary,
	_check_batch_dashboard_access,
	_course_progress_by_member,
	_isin,
)
from lms.lms.dashboard.common import (
	DELTA_WINDOW_DAYS,
	_assignment_rows,
	_clamp_page,
	_count_where,
	_month_ago,
	_newest_first,
	_percent,
	_quiz_rows,
	_reminder_member,
	_review_backlog_counts,
	_send_reminder,
	_trend_weeks,
	_validate_search,
	_validate_stage,
	_weekly_counts,
	_windowed_counts,
)
from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import feedback_rows, feedback_summary
from lms.lms.feedback import validate_feedback_page
from lms.lms.student_view import batch_learners

AGENDA_CLASSES = 3


AGENDA_DAYS = 7


AGENDA_EVALUATIONS = 20


@frappe.whitelist(methods=["GET"])
def get_batch_dashboard_stats(batch: str) -> dict:
	"""Schedule, progress, attendance, funnel, agenda and feedback for the batch dashboard."""
	context = _batch_dashboard_context(batch)
	now = context.now
	weeks = _trend_weeks(now)
	checkpoints = [
		*(min(get_datetime(str(week + timedelta(weeks=1))), now) for week in weeks),
		_month_ago(now),
	]
	summary = _batch_summary(context)
	enrolled = cint(summary.enrolled)
	counts = {key: cint(summary[key]) for key in BATCH_FILTERS}
	backlog = _batch_review_backlog(context, [*checkpoints, now])
	attendance = _batch_attendance(context, enrolled)
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	Certificate = frappe.qb.DocType("LMS Certificate")
	certificates = frappe.qb.from_(Certificate).where(Certificate.batch_name == context.name)
	joined = _weekly_counts(
		frappe.qb.from_(Enrollment).where(batch_learners(context.name)), Enrollment.creation, weeks
	)

	return {
		"enrolled": enrolled,
		"seat_count": cint(context.seat_count),
		"timeline": context.timeline,
		"counts": counts,
		"funnel": {
			"enrolled": enrolled,
			**{key: counts[key] for key in ("started", "completed", "evaluation_requested", "certified")},
		},
		"attendance": attendance.pop("summary"),
		"awaiting_review": backlog[-1],
		"has_assignments": bool(context.assignments),
		"total_assessments": len(context.assessments),
		"evaluations": {key: cint(summary[key]) for key in ("scheduled", "passed", "failed")},
		"courses": _batch_course_progress(context, enrolled),
		"agenda": _batch_agenda(context),
		"feedback": feedback_summary(context.name),
		"deltas": {
			"enrollments": {
				"current": cint(summary.enrolled_last_window),
				"previous": cint(summary.enrolled_previous_window),
			},
			"attendance_rate": attendance["windows"],
			"awaiting_review": {"current": backlog[-1], "previous": backlog[-2]},
			"certificates": _windowed_counts(
				certificates, Certificate.issue_date, _count_where, getdate(now)
			),
		},
		"weekly": {
			"weeks": [str(week) for week in weeks],
			"enrollments": joined,
			"awaiting_review": backlog[:-2],
			"certificates": _weekly_counts(certificates, Certificate.issue_date, weeks),
			**_batch_weekly_learning(context, weeks, enrolled, joined),
		},
	}


def _batch_weekly_learning(context: frappe._dict, weeks: list, enrolled: int, joined: list[int]) -> dict:
	"""Lessons the batch's students completed each week, and how many of them completed none.

	There is no stored history of who was on track or at risk, so the cards trend on
	what drives both: lessons getting done, and students going quiet."""
	courses = [row.course for row in context.courses]
	if not courses:
		return {"lessons_completed": [0] * len(weeks), "idle": [0] * len(weeks)}
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	Progress = frappe.qb.DocType("LMS Course Progress")
	completions = (
		frappe.qb.from_(Progress)
		.join(Enrollment)
		.on(Enrollment.member == Progress.member)
		.where(batch_learners(context.name) & Progress.course.isin(courses) & (Progress.status == "Complete"))
	)
	lessons = _weekly_counts(completions, Progress.creation, weeks)
	learners = _weekly_counts(completions, Progress.creation, weeks, fn.Count(Progress.member).distinct())
	enrolled_by = enrolled - sum(joined)
	idle = []
	for index, active in enumerate(learners):
		enrolled_by += joined[index]
		idle.append(max(enrolled_by - active, 0))
	return {"lessons_completed": lessons, "idle": idle}


@frappe.whitelist(methods=["GET"])
def get_batch_feedback_list(
	batch: str, low_only: bool = False, start: int = 0, page_length: int = 20
) -> list:
	"""A page of a batch's feedback, newest first. `page_length=0` returns every row."""
	validate_feedback_page(low_only, start, page_length)
	_check_batch_dashboard_access(batch)
	return feedback_rows(batch, low_only=low_only, start=start, page_length=page_length)


@frappe.whitelist(methods=["GET"])
def get_batch_assessment_stats(batch: str) -> dict:
	"""Attempts and results of the batch's quizzes and assignments, by its enrolled students."""
	context = _batch_dashboard_context(batch)
	Quiz = frappe.qb.DocType("LMS Quiz")
	QuizSubmission = frappe.qb.DocType("LMS Quiz Submission")
	Assignment = frappe.qb.DocType("LMS Assignment")
	AssignmentSubmission = frappe.qb.DocType("LMS Assignment Submission")
	quizzes = _batch_members_only(frappe.qb.from_(QuizSubmission), QuizSubmission, context.name).where(
		_isin(QuizSubmission.quiz, context.quizzes)
	)
	assignments = _batch_members_only(
		frappe.qb.from_(AssignmentSubmission), AssignmentSubmission, context.name
	).where(_isin(AssignmentSubmission.assignment, context.assignments))
	own_quizzes = (
		frappe.qb.from_(Quiz)
		.select(Quiz.name, Quiz.title)
		.where(_isin(Quiz.name, context.quizzes))
		.run(as_dict=True)
	)
	own_assignments = (
		frappe.qb.from_(Assignment)
		.select(Assignment.name, Assignment.title)
		.where(_isin(Assignment.name, context.assignments))
		.run(as_dict=True)
	)
	return {
		"quizzes": _quiz_rows(quizzes, QuizSubmission, own_quizzes),
		"assignments": _assignment_rows(assignments, AssignmentSubmission, own_assignments),
	}


@frappe.whitelist(methods=["GET"])
def get_batch_students(
	batch: str,
	stage: str | None = None,
	search: str | None = None,
	start: int = 0,
	page_length: int = 20,
	live_class: str | None = None,
	attendance: str | None = None,
) -> dict:
	"""One page of the batch's students, newest enrollment first.

	`live_class` with `attendance` ("attended" or "missed") narrows the page to the
	students who joined, or did not join, one of the batch's live classes."""
	context = _batch_dashboard_context(batch)
	stage = _validate_stage(stage, BATCH_FILTERS)
	search = _validate_search(search)
	start, page_length = _clamp_page(start, page_length)
	live_class, attendance = _validate_class_filter(context, live_class, attendance)

	query, fields, Enrollment = _batch_students_query(context, stage, search)
	if live_class:
		Participant = frappe.qb.DocType("LMS Live Class Participant")
		joined = (
			frappe.qb.from_(Participant)
			.select(Participant.member)
			.where(Participant.live_class == live_class)
		)
		query = query.where(
			Enrollment.member.isin(joined) if attendance == "attended" else Enrollment.member.notin(joined)
		)
	total = query.select(fn.Count(Enrollment.name)).run()[0][0]
	rows = _newest_first(query.select(*fields), Enrollment).limit(page_length).offset(start).run(as_dict=True)
	progress = _course_progress_by_member(context, [row.member for row in rows])
	return {
		"total": cint(total),
		"rows": [_batch_student_row(row, context, progress) for row in rows],
	}


@frappe.whitelist(methods=["POST"])
def send_batch_reminder(batch: str, enrollment: str) -> dict:
	"""Email one student of the batch a nudge back to their batch."""
	if not isinstance(batch, str) or not batch:
		frappe.throw(_("Pass the batch name as text."), title=_("Invalid batch"))
	if not can_author_batch(batch):
		frappe.throw(
			_("Only this batch's instructors, evaluators and Moderators can send reminders."),
			frappe.PermissionError,
			title=_("Not permitted"),
		)
	member = _reminder_member(
		"LMS Batch Enrollment", enrollment, "batch", batch, _("This student is not enrolled in this batch.")
	)
	title = frappe.db.get_value("LMS Batch", batch, "title")
	return _send_reminder("LMS Batch Enrollment", enrollment, member, title, f"batches/{batch}", None)


CLASS_ATTENDANCE_FILTERS = ("attended", "missed")


def _validate_class_filter(context: frappe._dict, live_class, attendance) -> tuple[str | None, str | None]:
	if live_class is None or live_class == "":
		return None, None
	if not isinstance(live_class, str) or live_class not in {row.name for row in context.classes}:
		frappe.throw(_("This live class is not part of this batch."), title=_("Invalid live class"))
	if attendance not in CLASS_ATTENDANCE_FILTERS:
		frappe.throw(
			_("Attendance must be one of {0}, got {1}.").format(
				", ".join(CLASS_ATTENDANCE_FILTERS), repr(attendance)
			),
			title=_("Invalid attendance"),
		)
	return live_class, attendance


@frappe.whitelist(methods=["GET"])
def get_batch_class_attendance(batch: str, live_class: str) -> dict:
	"""Who of the batch's students attended one of its live classes, for how long, and who missed it."""
	context = _batch_dashboard_context(batch)
	if not isinstance(live_class, str) or not live_class:
		frappe.throw(_("Pass the live class name as text."), title=_("Invalid live class"))
	details = next((row for row in context.classes if row.name == live_class), None)
	if not details:
		frappe.throw(_("This live class is not part of this batch."), frappe.DoesNotExistError)

	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	User = frappe.qb.DocType("User")
	member_fields = (
		fn.Max(User.username).as_("username"),
		fn.Max(fn.Coalesce(User.full_name, Enrollment.member_name)).as_("member_name"),
		fn.Max(fn.Coalesce(User.user_image, Enrollment.member_image)).as_("member_image"),
	)
	attended = (
		frappe.qb.from_(Enrollment)
		.join(Participant)
		.on((Participant.member == Enrollment.member) & (Participant.live_class == live_class))
		.left_join(User)
		.on(User.name == Enrollment.member)
		.select(
			*member_fields,
			fn.Sum(fn.Coalesce(Participant.duration, 0)).as_("duration"),
			fn.Min(Participant.joined_at).as_("joined_at"),
		)
		.where(batch_learners(batch))
		.groupby(Enrollment.member)
		.orderby(Enrollment.member)
		.run(as_dict=True)
	)
	missed = (
		frappe.qb.from_(Enrollment)
		.left_join(Participant)
		.on((Participant.member == Enrollment.member) & (Participant.live_class == live_class))
		.left_join(User)
		.on(User.name == Enrollment.member)
		.select(*member_fields)
		.where(batch_learners(batch) & Participant.name.isnull())
		.groupby(Enrollment.member)
		.orderby(Enrollment.member)
		.run(as_dict=True)
	)
	return {
		"live_class": {key: details[key] for key in ("name", "title", "date", "time", "duration")},
		"attended": [{**row, "duration": cint(row.duration)} for row in attended],
		"missed": missed,
	}


def _batch_attendance(context: frappe._dict, enrolled: int) -> dict:
	"""Attendance of the batch's students at each held class, overall, and over the last two months."""
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	attended = dict(
		_batch_members_only(frappe.qb.from_(Participant), Participant, context.name)
		.select(Participant.live_class, fn.Count(Participant.member).distinct())
		.where(_isin(Participant.live_class, context.held))
		.groupby(Participant.live_class)
		.run()
	)
	held = [row for row in context.classes if row.name in context.held]
	classes = [
		{
			"name": row.name,
			"title": row.title,
			"date": row.date,
			"time": row.time,
			"duration": cint(row.duration),
			"attended": cint(attended.get(row.name)),
			"rate": _percent(attended.get(row.name), enrolled),
		}
		for row in held
	]

	def rate_of(rows):
		return _percent(sum(row["attended"] for row in rows), enrolled * len(rows)) if rows else None

	today = getdate(context.now)
	window_start = add_days(today, -DELTA_WINDOW_DAYS)
	previous_start = add_days(today, -2 * DELTA_WINDOW_DAYS)
	return {
		"summary": {
			"held": len(held),
			"upcoming": len(context.classes) - len(held),
			"attended": sum(row["attended"] for row in classes),
			"rate": rate_of(classes),
			"classes": classes,
			"upcoming_classes": [
				{key: row[key] for key in ("name", "title", "date", "time")}
				for row in context.classes
				if row.name not in context.held
			],
		},
		"windows": {
			"current": rate_of([row for row in classes if getdate(row["date"]) >= window_start]),
			"previous": rate_of(
				[row for row in classes if previous_start <= getdate(row["date"]) < window_start]
			),
		},
	}


def _batch_review_backlog(context: frappe._dict, checkpoints: list) -> list[int]:
	"""Submissions of the batch's students to its assignments waiting for a grade at each checkpoint."""
	Submission = frappe.qb.DocType("LMS Assignment Submission")
	query = _batch_members_only(frappe.qb.from_(Submission), Submission, context.name).where(
		_isin(Submission.assignment, context.assignments)
	)
	return _review_backlog_counts(query, Submission, checkpoints)


def _batch_course_progress(context: frappe._dict, enrolled: int) -> list[dict]:
	"""Each batch course's average progress across the batch's students, and how many finished it."""
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	per_member = (
		_batch_members_only(frappe.qb.from_(Enrollment), Enrollment, context.name)
		.select(
			Enrollment.course,
			Enrollment.member,
			fn.Max(fn.Coalesce(Enrollment.progress, 0)).as_("progress"),
		)
		.where(_isin(Enrollment.course, context.course_names))
		.groupby(Enrollment.course, Enrollment.member)
		.as_("per_member")
	)
	totals = {
		row.course: row
		for row in frappe.qb.from_(per_member)
		.select(
			per_member.course,
			fn.Sum(per_member.progress).as_("progress"),
			_count_where(per_member.progress >= 100).as_("completed"),
		)
		.groupby(per_member.course)
		.run(as_dict=True)
	}
	return [
		{
			"course": course.course,
			"title": course.title or course.course,
			"average_progress": flt(flt(totals[course.course].progress) / enrolled, 1)
			if enrolled and course.course in totals
			else 0.0,
			"completed": cint(totals[course.course].completed) if course.course in totals else 0,
		}
		for course in context.courses
	]


def _batch_agenda(context: frappe._dict) -> dict:
	"""The next live classes and this week's evaluations."""
	upcoming = [row for row in context.classes if row.name not in context.held][:AGENDA_CLASSES]
	hosts = {row.host for row in upcoming if row.host}
	host_names = dict(
		frappe.get_all("User", {"name": ["in", list(hosts)]}, ["name", "full_name"], as_list=True)
	)
	Request = frappe.qb.DocType("LMS Certificate Request")
	User = frappe.qb.DocType("User")
	today = getdate(context.now)
	this_week = (
		(Request.batch_name == context.name)
		& (Request.status == "Upcoming")
		& (Request.date >= today)
		& (Request.date < add_days(today, AGENDA_DAYS))
	)
	evaluations = (
		frappe.qb.from_(Request)
		.left_join(User)
		.on(User.name == Request.member)
		.select(
			Request.name,
			User.username,
			fn.Coalesce(User.full_name, Request.member_name).as_("member_name"),
			User.user_image.as_("member_image"),
			Request.course_title,
			Request.date,
			Request.start_time,
		)
		.where(this_week)
		.orderby(Request.date)
		.orderby(Request.start_time)
		.limit(AGENDA_EVALUATIONS)
		.run(as_dict=True)
	)
	total = frappe.qb.from_(Request).select(fn.Count(Request.name)).where(this_week).run()[0][0]
	return {
		"classes": [
			{
				**{key: row[key] for key in ("name", "title", "date", "time", "join_url")},
				"duration": cint(row.duration),
				"timezone": row.timezone or context.timezone,
				"host_name": host_names.get(row.host),
			}
			for row in upcoming
		],
		"evaluations": evaluations,
		"evaluations_total": cint(total),
	}
