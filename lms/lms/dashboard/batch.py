# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""The batch dashboard's endpoints: stats, students, attendance and reminders."""

import frappe
from frappe import _
from frappe.utils import (
	cint,
	getdate,
)
from pypika import functions as fn

from lms.lms.dashboard.batch_context import batch_dashboard_context, check_batch_dashboard_access, isin
from lms.lms.dashboard.batch_members import (
	BATCH_FILTERS,
	batch_members_only,
	batch_student_row,
	batch_students_query,
	batch_summary,
	course_progress_by_member,
)
from lms.lms.dashboard.common import (
	clamp_page,
	count_where,
	newest_first,
	percent,
	trend_weeks,
	validate_search,
	validate_stage,
	weekly_counts,
	windowed_counts,
)
from lms.lms.dashboard.reminders import reminder_member, send_reminder
from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import feedback_rows, feedback_summary
from lms.lms.feedback import validate_feedback_page
from lms.lms.student_view import batch_learners


@frappe.whitelist(methods=["GET"])
def get_batch_dashboard_stats(batch: str) -> dict:
	"""Schedule, progress, attendance, funnel and feedback for the batch dashboard."""
	context = batch_dashboard_context(batch)
	now = context.now
	weeks = trend_weeks(now)
	summary = batch_summary(context)
	enrolled = cint(summary.enrolled)
	counts = {key: cint(summary[key]) for key in BATCH_FILTERS}
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	Certificate = frappe.qb.DocType("LMS Certificate")
	certificates = frappe.qb.from_(Certificate).where(Certificate.batch_name == context.name)
	joined = weekly_counts(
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
		"attendance": _batch_attendance(context, enrolled),
		"evaluations": {key: cint(summary[key]) for key in ("scheduled", "passed")},
		"feedback": feedback_summary(context.name),
		"deltas": {
			"enrollments": {
				"current": cint(summary.enrolled_last_window),
				"previous": cint(summary.enrolled_previous_window),
			},
			"certificates": windowed_counts(certificates, Certificate.issue_date, count_where, getdate(now)),
		},
		"weekly": {
			"enrollments": joined,
			"certificates": weekly_counts(certificates, Certificate.issue_date, weeks),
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
	lessons = weekly_counts(completions, Progress.creation, weeks)
	learners = weekly_counts(completions, Progress.creation, weeks, fn.Count(Progress.member).distinct())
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
	check_batch_dashboard_access(batch)
	return feedback_rows(batch, low_only=low_only, start=start, page_length=page_length)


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
	context = batch_dashboard_context(batch)
	stage = validate_stage(stage, BATCH_FILTERS)
	search = validate_search(search)
	start, page_length = clamp_page(start, page_length)
	live_class, attendance = _validate_class_filter(context, live_class, attendance)

	query, fields, Enrollment = batch_students_query(context, stage, search)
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
	rows = newest_first(query.select(*fields), Enrollment).limit(page_length).offset(start).run(as_dict=True)
	progress = course_progress_by_member(context, [row.member for row in rows])
	return {
		"total": cint(total),
		"rows": [batch_student_row(row, context, progress) for row in rows],
	}


@frappe.whitelist(methods=["POST"])
def send_batch_reminder(batch: str, enrollment: str) -> dict:
	"""Email one student of the batch a nudge back to their batch."""
	check_batch_dashboard_access(batch)
	member = reminder_member(
		"LMS Batch Enrollment", enrollment, "batch", batch, _("This student is not enrolled in this batch.")
	)
	title = frappe.db.get_value("LMS Batch", batch, "title")
	return send_reminder("LMS Batch Enrollment", enrollment, member, title, f"batches/{batch}", None)


CLASS_ATTENDANCE_FILTERS = ("attended", "missed")


def _validate_class_filter(
	context: frappe._dict, live_class: str | None, attendance: str | None
) -> tuple[str | None, str | None]:
	if live_class is None or live_class == "":
		return None, None
	if live_class not in {row.name for row in context.classes}:
		frappe.throw(_("This live class is not part of this batch."), title=_("Invalid live class"))
	if attendance not in CLASS_ATTENDANCE_FILTERS:
		frappe.throw(
			_("Attendance must be one of {0}, got {1}.").format(
				", ".join(CLASS_ATTENDANCE_FILTERS), repr(attendance)
			),
			title=_("Invalid attendance"),
		)
	return live_class, attendance


def _batch_attendance(context: frappe._dict, enrolled: int) -> dict:
	"""How many of the batch's students joined each class held so far."""
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	attended = dict(
		batch_members_only(frappe.qb.from_(Participant), Participant, context.name)
		.select(Participant.live_class, fn.Count(Participant.member).distinct())
		.where(isin(Participant.live_class, context.held))
		.groupby(Participant.live_class)
		.run()
	)
	classes = [
		{
			**{key: row[key] for key in ("name", "title", "date", "time")},
			"attended": cint(attended.get(row.name)),
		}
		for row in context.classes
		if row.name in context.held
	]
	return {
		"held": len(classes),
		"rate": percent(sum(row["attended"] for row in classes), enrolled * len(classes)),
		"classes": classes,
	}
