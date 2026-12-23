"""Who is in a batch and how each is doing: the queries every batch dashboard view reads."""

import frappe
from frappe.query_builder import Case
from frappe.utils import add_days, cint, flt, getdate
from pypika import functions as fn
from pypika.queries import QueryBuilder, Table
from pypika.terms import Criterion

from lms.lms.dashboard.batch_context import isin
from lms.lms.dashboard.batch_facts import (
	member_activity,
	member_attendance,
	member_certificates,
	member_course_progress,
	member_evaluations,
	member_passes,
	member_requests,
)
from lms.lms.dashboard.common import DELTA_WINDOW_DAYS, INACTIVE_AFTER_DAYS, count_where, month_ago
from lms.lms.dashboard.students import student_row, students_query
from lms.lms.student_view import batch_learners, learner_condition

BATCH_FILTERS = (
	"on_track",
	"behind",
	"at_risk",
	"not_started",
	"completed",
	"certified",
	"started",
	"evaluation_requested",
	"no_evaluation",
)

EVALUATION_STATES = ("passed", "scheduled", "failed")


def _batch_roster(batch: str) -> QueryBuilder:
	Roster = frappe.qb.DocType("LMS Batch Enrollment").as_("roster")
	return (
		frappe.qb.from_(Roster)
		.select(Roster.member)
		.where((Roster.batch == batch) & learner_condition(Roster))
	)


def batch_members_only(query: QueryBuilder, Submission: Table, batch: str) -> QueryBuilder:
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	return query.join(Enrollment).on((Enrollment.member == Submission.member) & batch_learners(batch))


def _inactive_condition(context: frappe._dict, Enrollment: Table, activity: QueryBuilder) -> Criterion:
	"""Idle for two weeks counts once the batch and the student's enrollment are both that old."""
	cutoff = add_days(context.now, -INACTIVE_AFTER_DAYS)
	if getdate(context.timeline["start_date"]) > getdate(cutoff):
		return Enrollment.name.isnull()
	return (Enrollment.creation < cutoff) & (activity.last_active.isnull() | (activity.last_active < cutoff))


def batch_member_facts(context: frappe._dict) -> tuple[QueryBuilder, frappe._dict]:
	"""The batch's enrollments joined to each member's course progress, attendance, assessments,
	evaluation and last activity, with the conditions the filters are built from."""
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	roster = _batch_roster(context.name)
	progress = member_course_progress(context, roster)
	attendance = member_attendance(context, roster)
	certificates = member_certificates(context.name)
	evaluations = member_evaluations(context.name)
	requests = member_requests(context.name, getdate(context.now))
	activity = member_activity(context, roster)
	passes = member_passes(context, roster)

	query = frappe.qb.from_(Enrollment)
	for subquery in (progress, attendance, certificates, evaluations, requests, activity, passes):
		query = query.left_join(subquery).on(subquery.member == Enrollment.member)
	query = query.where(batch_learners(context.name))

	courses = len(context.courses)
	never, always = Enrollment.name.isnull(), Enrollment.name.isnotnull()
	progress_total = fn.Coalesce(progress.progress_total, 0)
	courses_completed = fn.Coalesce(progress.courses_completed, 0)
	attended = fn.Coalesce(attendance.attended, 0)

	facts = frappe._dict(
		enrollment=Enrollment,
		progress_total=progress_total,
		courses_completed=courses_completed,
		attended=attended,
		assessments_passed=fn.Coalesce(passes.assessments_passed, 0),
		certificate=certificates.certificate,
		evaluation_passed=fn.Coalesce(evaluations.evaluation_passed, 0),
		evaluation_failed=fn.Coalesce(evaluations.evaluation_failed, 0),
		evaluated=evaluations.member,
		requested_on=requests.requested_on,
		scheduled_on=requests.scheduled_on,
		last_active=activity.last_active,
		finished=(courses_completed >= courses) if courses else never,
		# Average progress across the courses at least the share of the batch gone by.
		on_schedule=(progress_total >= context.expected * courses) if courses else always,
		low_attendance=(attended * 2 < len(context.held)) if context.held else never,
		inactive=_inactive_condition(context, Enrollment, activity),
	)
	return query, facts


def batch_conditions(facts: frappe._dict) -> dict[str, Criterion]:
	"""The SQL condition of each of BATCH_FILTERS, and of the three evaluation states. The funnel
	steps nest: each holds only students who also reached the step before it."""
	certified = facts.certificate.isnotnull()
	finished = certified | facts.finished
	started = certified | (facts.progress_total > 0)
	on_track = finished | facts.on_schedule
	requested = facts.requested_on.isnotnull() | facts.evaluated.isnotnull()
	passed = certified | (facts.evaluation_passed == 1)
	return {
		"certified": certified,
		"completed": finished,
		"started": started,
		"not_started": started.negate(),
		"evaluation_requested": certified | (facts.finished & requested),
		"no_evaluation": certified.negate() & facts.finished & requested.negate(),
		"on_track": on_track,
		"behind": on_track.negate(),
		"at_risk": finished.negate() & (facts.low_attendance | facts.inactive),
		"passed": passed,
		"scheduled": facts.scheduled_on.isnotnull() & passed.negate(),
		"failed": (facts.evaluation_failed == 1) & passed.negate() & facts.scheduled_on.isnull(),
	}


def batch_summary(context: frappe._dict) -> frappe._dict:
	query, facts = batch_member_facts(context)
	conditions = batch_conditions(facts)
	enrolled_on = facts.enrollment.creation
	window_start = month_ago(context.now)
	previous_window_start = add_days(context.now, -2 * DELTA_WINDOW_DAYS)
	return query.select(
		fn.Count(facts.enrollment.name).as_("enrolled"),
		*(count_where(conditions[key]).as_(key) for key in (*BATCH_FILTERS, *EVALUATION_STATES)),
		count_where(enrolled_on >= window_start).as_("enrolled_last_window"),
		count_where((enrolled_on >= previous_window_start) & (enrolled_on < window_start)).as_(
			"enrolled_previous_window"
		),
	).run(as_dict=True)[0]


def batch_students_query(
	context: frappe._dict, stage: str | None, search: str | None
) -> tuple[QueryBuilder, tuple, Table]:
	"""The batch's students query with no select list, its row fields, and the enrollment table."""
	query, facts = batch_member_facts(context)
	conditions = batch_conditions(facts)
	return students_query(
		query,
		facts,
		conditions,
		stage,
		search,
		(
			facts.progress_total.as_("progress_total"),
			facts.courses_completed.as_("courses_completed"),
			facts.attended.as_("attended"),
			facts.assessments_passed.as_("assessments_passed"),
			facts.scheduled_on.as_("scheduled_on"),
			facts.requested_on.as_("requested_on"),
			*(
				Case().when(conditions[key], 1).else_(0).as_(key)
				for key in ("on_track", "at_risk", *EVALUATION_STATES)
			),
		),
	)


def course_progress_by_member(context: frappe._dict, members: list[str]) -> dict:
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	rows = (
		frappe.qb.from_(Enrollment)
		.select(Enrollment.member, Enrollment.course, fn.Max(Enrollment.progress).as_("progress"))
		.where(isin(Enrollment.course, context.course_names) & isin(Enrollment.member, members))
		.groupby(Enrollment.member, Enrollment.course)
		.run(as_dict=True)
	)
	return {(row.member, row.course): flt(row.progress) for row in rows}


def _evaluation_status(row: frappe._dict) -> dict:
	if row.passed:
		return {"status": "passed", "date": None}
	if row.scheduled:
		return {"status": "scheduled", "date": row.scheduled_on}
	if row.failed:
		return {"status": "failed", "date": None}
	if row.requested_on:
		return {"status": "scheduled", "date": row.requested_on}
	return {"status": "not_requested", "date": None}


def _track(row: frappe._dict, courses: int) -> str:
	"""The one word the list and the student view describe a student by."""
	if row.certificate or (courses and cint(row.courses_completed) >= courses):
		return "completed"
	if row.at_risk:
		return "at_risk"
	if not flt(row.progress_total):
		return "not_started"
	return "on_track" if row.on_track else "behind"


def batch_student_row(row: frappe._dict, context: frappe._dict, progress: dict) -> dict:
	courses = len(context.courses)
	return {
		**student_row(row),
		"progress": flt(flt(row.progress_total) / courses, 1) if courses else 0.0,
		"courses": [
			{
				"course": course.course,
				"title": course.title or course.course,
				"progress": progress.get((row.member, course.course), 0.0),
			}
			for course in context.courses
		],
		"courses_completed": cint(row.courses_completed),
		"total_courses": courses,
		"attended": cint(row.attended),
		"held": len(context.held),
		"assessments_passed": cint(row.assessments_passed),
		"total_assessments": len(context.assessments),
		"evaluation": _evaluation_status(row),
		"on_track": bool(row.on_track),
		"at_risk": bool(row.at_risk),
		"track": _track(row, courses),
	}
