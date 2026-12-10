"""Who is in a batch and how each is doing: the queries every batch dashboard view reads."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.query_builder import Case
from frappe.utils import add_days, cint, flt, get_system_timezone, get_time, getdate, now_datetime
from pypika import functions as fn

from lms.lms.access.batch import can_author_batch
from lms.lms.dashboard.common import (
	DELTA_WINDOW_DAYS,
	INACTIVE_AFTER_DAYS,
	_count_where,
	_month_ago,
	_payment_status,
	_student_email,
	_student_search,
)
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


def _batch_dashboard_context(batch) -> frappe._dict:
	"""The batch's dates, courses, assessments and live classes, once access is checked."""
	_check_batch_dashboard_access(batch)
	context = frappe.db.get_value(
		"LMS Batch",
		batch,
		["name", "start_date", "end_date", "evaluation_end_date", "seat_count", "paid_batch", "timezone"],
		as_dict=True,
	)
	BatchCourse = frappe.qb.DocType("Batch Course")
	Assessment = frappe.qb.DocType("LMS Assessment")
	LiveClass = frappe.qb.DocType("LMS Live Class")
	context.courses = (
		frappe.qb.from_(BatchCourse)
		.select(BatchCourse.course, BatchCourse.title)
		.where((BatchCourse.parent == batch) & (BatchCourse.parenttype == "LMS Batch"))
		.orderby(BatchCourse.idx)
		.run(as_dict=True)
	)
	context.assessments = (
		frappe.qb.from_(Assessment)
		.select(Assessment.assessment_type, Assessment.assessment_name)
		.where((Assessment.parent == batch) & (Assessment.parenttype == "LMS Batch"))
		.run(as_dict=True)
	)
	context.classes = (
		frappe.qb.from_(LiveClass)
		.select(
			LiveClass.name,
			LiveClass.title,
			LiveClass.date,
			LiveClass.time,
			LiveClass.duration,
			LiveClass.timezone,
			LiveClass.host,
			LiveClass.join_url,
		)
		.where(LiveClass.batch_name == batch)
		.orderby(LiveClass.date)
		.orderby(LiveClass.time)
		.run(as_dict=True)
	)

	def of_type(doctype):
		return [row.assessment_name for row in context.assessments if row.assessment_type == doctype]

	context.course_names = [row.course for row in context.courses]
	context.quizzes = of_type("LMS Quiz")
	context.assignments = of_type("LMS Assignment")
	context.exercises = of_type("LMS Programming Exercise")
	context.now = now_datetime()
	today = getdate(context.now)
	start = getdate(context.start_date or today)
	end = max(getdate(context.end_date or start), start)
	context.timeline = _batch_timeline(start, end, today)
	context.timeline.update(
		{"start_date": start, "end_date": end, "evaluation_end_date": context.evaluation_end_date}
	)
	context.expected = _elapsed_share(start, end, today) * 100
	context.held = [row.name for row in context.classes if _class_has_ended(row, context.timezone)]
	return context


def _check_batch_dashboard_access(batch) -> None:
	if not isinstance(batch, str) or not batch:
		frappe.throw(_("Pass the batch name as text."), title=_("Invalid batch"))
	if not can_author_batch(batch):
		frappe.throw(
			_("Only this batch's instructors, evaluators and Moderators can see its dashboard."),
			frappe.PermissionError,
			title=_("Not permitted"),
		)
	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("Batch {0} does not exist.").format(batch), frappe.DoesNotExistError)


def _elapsed_share(start, end, today) -> float:
	"""How much of the batch has gone by, from 0 before it starts to 1 once it ends."""
	days = (end - start).days + 1
	return min(max((today - start).days / days, 0), 1)


def _batch_timeline(start, end, today) -> dict:
	days = (end - start).days + 1
	weeks = -(-days // 7)
	timeline = {
		"state": "live",
		"days": days,
		"day": (today - start).days + 1,
		"weeks": weeks,
		"week": 0,
		"elapsed": flt(_elapsed_share(start, end, today) * 100, 1),
		"days_to_start": None,
		"days_since_end": None,
	}
	if today < start:
		timeline.update(state="upcoming", day=0, days_to_start=(start - today).days)
	elif today > end:
		timeline.update(state="ended", day=days, week=weeks, days_since_end=(today - end).days)
	else:
		timeline["week"] = (timeline["day"] - 1) // 7 + 1
	return timeline


def _class_has_ended(live_class: frappe._dict, batch_timezone: str | None) -> bool:
	"""A class is held once its scheduled end has passed, in the class's own time zone."""
	if not live_class.date:
		return False
	starts = datetime.combine(getdate(live_class.date), get_time(live_class.time or "00:00:00"))
	ends = starts + timedelta(minutes=cint(live_class.duration))
	return ends <= _now_in(live_class.timezone or batch_timezone)


def _now_in(timezone: str | None) -> datetime:
	try:
		zone = ZoneInfo(timezone or get_system_timezone())
	except (ValueError, ZoneInfoNotFoundError):
		zone = ZoneInfo(get_system_timezone())
	return datetime.now(zone).replace(tzinfo=None)


def _isin(field, values: list):
	"""`field IN values`, which for no values matches nothing rather than being invalid SQL."""
	return field.isin(values) if values else field.isnull() & field.isnotnull()


def _batch_roster(batch: str):
	Roster = frappe.qb.DocType("LMS Batch Enrollment").as_("roster")
	return (
		frappe.qb.from_(Roster)
		.select(Roster.member)
		.where((Roster.batch == batch) & learner_condition(Roster))
	)


def _batch_members_only(query, Submission, batch: str):
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	return query.join(Enrollment).on((Enrollment.member == Submission.member) & batch_learners(batch))


def _batch_member_facts(context: frappe._dict):
	"""The batch's enrollments joined to each member's course progress, attendance, assessments,
	evaluation and last activity, with the conditions the filters are built from."""
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	roster = _batch_roster(context.name)
	progress = _member_course_progress(context, roster)
	attendance = _member_attendance(context, roster)
	certificates = _member_certificates(context.name)
	evaluations = _member_evaluations(context.name)
	requests = _member_requests(context.name, getdate(context.now))
	activity = _member_activity(context, roster)
	passes = _member_passes(context, roster)

	query = frappe.qb.from_(Enrollment)
	for subquery in (progress, attendance, certificates, evaluations, requests, activity, passes):
		query = query.left_join(subquery).on(subquery.member == Enrollment.member)
	query = query.where(batch_learners(context.name))

	courses = len(context.courses)
	never, always = Enrollment.name.isnull(), Enrollment.name.isnotnull()
	cutoff = add_days(context.now, -INACTIVE_AFTER_DAYS)
	progress_total = fn.Coalesce(progress.progress_total, 0)
	courses_completed = fn.Coalesce(progress.courses_completed, 0)
	attended = fn.Coalesce(attendance.attended, 0)
	# Idle for two weeks counts once the batch and the student's enrollment are both that old.
	inactive = never
	if getdate(context.timeline["start_date"]) <= getdate(cutoff):
		inactive = (Enrollment.creation < cutoff) & (
			activity.last_active.isnull() | (activity.last_active < cutoff)
		)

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
		inactive=inactive,
	)
	return query, facts


def _batch_filter_condition(key: str, facts: frappe._dict):
	"""The SQL condition for one of BATCH_FILTERS. The funnel steps nest: each holds only
	students who also reached the step before it."""
	certified = facts.certificate.isnotnull()
	if key == "certified":
		return certified
	finished = certified | facts.finished
	if key == "completed":
		return finished
	started = certified | (facts.progress_total > 0)
	if key == "started":
		return started
	if key == "not_started":
		return started.negate()
	if key == "evaluation_requested":
		return certified | (facts.finished & (facts.requested_on.isnotnull() | facts.evaluated.isnotnull()))
	if key == "no_evaluation":
		return certified.negate() & facts.finished & facts.requested_on.isnull() & facts.evaluated.isnull()
	on_track = finished | facts.on_schedule
	if key == "on_track":
		return on_track
	if key == "behind":
		return on_track.negate()
	return finished.negate() & (facts.low_attendance | facts.inactive)


def _evaluation_conditions(facts: frappe._dict) -> dict:
	passed = facts.certificate.isnotnull() | (facts.evaluation_passed == 1)
	scheduled = facts.scheduled_on.isnotnull() & passed.negate()
	failed = (facts.evaluation_failed == 1) & passed.negate() & facts.scheduled_on.isnull()
	return {"passed": passed, "scheduled": scheduled, "failed": failed}


def _batch_summary(context: frappe._dict) -> frappe._dict:
	query, facts = _batch_member_facts(context)
	enrolled_on = facts.enrollment.creation
	window_start = _month_ago(context.now)
	previous_window_start = add_days(context.now, -2 * DELTA_WINDOW_DAYS)
	return query.select(
		fn.Count(facts.enrollment.name).as_("enrolled"),
		*(_count_where(_batch_filter_condition(key, facts)).as_(key) for key in BATCH_FILTERS),
		*(_count_where(condition).as_(key) for key, condition in _evaluation_conditions(facts).items()),
		_count_where(enrolled_on >= window_start).as_("enrolled_last_window"),
		_count_where((enrolled_on >= previous_window_start) & (enrolled_on < window_start)).as_(
			"enrolled_previous_window"
		),
	).run(as_dict=True)[0]


def _member_course_progress(context: frappe._dict, roster):
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	per_course = (
		frappe.qb.from_(Enrollment)
		.select(Enrollment.member, fn.Max(fn.Coalesce(Enrollment.progress, 0)).as_("progress"))
		.where(_isin(Enrollment.course, context.course_names) & Enrollment.member.isin(roster))
		.groupby(Enrollment.member, Enrollment.course)
		.as_("per_course")
	)
	return (
		frappe.qb.from_(per_course)
		.select(
			per_course.member,
			fn.Sum(per_course.progress).as_("progress_total"),
			_count_where(per_course.progress >= 100).as_("courses_completed"),
		)
		.groupby(per_course.member)
		.as_("progress")
	)


def _member_attendance(context: frappe._dict, roster):
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	return (
		frappe.qb.from_(Participant)
		.select(Participant.member, fn.Count(Participant.live_class).distinct().as_("attended"))
		.where(_isin(Participant.live_class, context.held) & Participant.member.isin(roster))
		.groupby(Participant.member)
		.as_("attendance")
	)


def _member_certificates(batch: str):
	Certificate = frappe.qb.DocType("LMS Certificate")
	return (
		frappe.qb.from_(Certificate)
		.select(Certificate.member, fn.Max(Certificate.name).as_("certificate"))
		.where(Certificate.batch_name == batch)
		.groupby(Certificate.member)
		.as_("certificates")
	)


def _member_evaluations(batch: str):
	Evaluation = frappe.qb.DocType("LMS Certificate Evaluation")

	def any_with(status):
		return fn.Max(Case().when(Evaluation.status == status, 1).else_(0))

	return (
		frappe.qb.from_(Evaluation)
		.select(
			Evaluation.member,
			any_with("Pass").as_("evaluation_passed"),
			any_with("Fail").as_("evaluation_failed"),
		)
		.where(Evaluation.batch_name == batch)
		.groupby(Evaluation.member)
		.as_("evaluations")
	)


def _member_requests(batch: str, today):
	Request = frappe.qb.DocType("LMS Certificate Request")
	upcoming = (Request.status == "Upcoming") & (Request.date >= today)
	return (
		frappe.qb.from_(Request)
		.select(
			Request.member,
			fn.Max(Request.date).as_("requested_on"),
			fn.Min(Case().when(upcoming, Request.date)).as_("scheduled_on"),
		)
		.where((Request.batch_name == batch) & (Request.status != "Cancelled"))
		.groupby(Request.member)
		.as_("requests")
	)


def _member_activity(context: frappe._dict, roster):
	"""Each member's latest lesson visit, quiz, assignment or exercise in the batch, or class joined."""
	Progress = frappe.qb.DocType("LMS Course Progress")
	Quiz = frappe.qb.DocType("LMS Quiz Submission")
	Assignment = frappe.qb.DocType("LMS Assignment Submission")
	Exercise = frappe.qb.DocType("LMS Programming Exercise Submission")
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	courses = context.course_names
	parts = (
		(Progress, Progress.modified, _isin(Progress.course, courses)),
		(Quiz, Quiz.creation, _isin(Quiz.quiz, context.quizzes) | _isin(Quiz.course, courses)),
		(
			Assignment,
			Assignment.creation,
			_isin(Assignment.assignment, context.assignments) | _isin(Assignment.course, courses),
		),
		(Exercise, Exercise.creation, _isin(Exercise.exercise, context.exercises)),
		(
			Participant,
			fn.Coalesce(Participant.joined_at, Participant.creation),
			_isin(Participant.live_class, [row.name for row in context.classes]),
		),
	)
	events = None
	for table, at, condition in parts:
		part = (
			frappe.qb.from_(table)
			.select(table.member, at.as_("at"))
			.where(condition & table.member.isin(roster))
		)
		events = part if events is None else events.union_all(part)
	events = events.as_("events")
	return (
		frappe.qb.from_(events)
		.select(events.member, fn.Max(events.at).as_("last_active"))
		.groupby(events.member)
		.as_("activity")
	)


def _member_passes(context: frappe._dict, roster):
	"""How many of the batch's assessments each member has passed."""
	Quiz = frappe.qb.DocType("LMS Quiz Submission")
	Assignment = frappe.qb.DocType("LMS Assignment Submission")
	Exercise = frappe.qb.DocType("LMS Programming Exercise Submission")
	quiz_passed = fn.Coalesce(Quiz.percentage, 0) >= fn.Coalesce(Quiz.passing_percentage, 0)
	parts = (
		(Quiz, Quiz.quiz, _isin(Quiz.quiz, context.quizzes) & quiz_passed),
		(
			Assignment,
			Assignment.assignment,
			_isin(Assignment.assignment, context.assignments) & (Assignment.status == "Pass"),
		),
		(
			Exercise,
			Exercise.exercise,
			_isin(Exercise.exercise, context.exercises) & (Exercise.status == "Passed"),
		),
	)
	passed = None
	for table, assessment, condition in parts:
		part = (
			frappe.qb.from_(table)
			.select(table.member, assessment.as_("assessment"))
			.where(condition & table.member.isin(roster))
		)
		passed = part if passed is None else passed.union_all(part)
	passed = passed.as_("passed")
	return (
		frappe.qb.from_(passed)
		.select(passed.member, fn.Count(passed.assessment).distinct().as_("assessments_passed"))
		.groupby(passed.member)
		.as_("passes")
	)


def _batch_students_query(context: frappe._dict, stage: str | None, search: str | None):
	"""The batch's students query with no select list, its row fields, and the enrollment table."""
	query, facts = _batch_member_facts(context)
	Enrollment = facts.enrollment
	User = frappe.qb.DocType("User")
	Payment = frappe.qb.DocType("LMS Payment")
	query = (
		query.left_join(User)
		.on(User.name == Enrollment.member)
		.left_join(Payment)
		.on(Payment.name == Enrollment.payment)
	)
	if stage:
		query = query.where(_batch_filter_condition(stage, facts))
	if search:
		query = query.where(_student_search(search, User, Enrollment))

	evaluation = _evaluation_conditions(facts)
	fields = (
		Enrollment.name.as_("enrollment"),
		Enrollment.member,
		fn.Coalesce(User.full_name, Enrollment.member_name).as_("member_name"),
		fn.Coalesce(User.user_image, Enrollment.member_image).as_("member_image"),
		User.username,
		_student_email(User),
		facts.progress_total.as_("progress_total"),
		facts.courses_completed.as_("courses_completed"),
		facts.attended.as_("attended"),
		facts.assessments_passed.as_("assessments_passed"),
		facts.last_active.as_("last_active"),
		facts.certificate.as_("certificate"),
		facts.scheduled_on.as_("scheduled_on"),
		facts.requested_on.as_("requested_on"),
		*(Case().when(condition, 1).else_(0).as_(key) for key, condition in evaluation.items()),
		Case().when(_batch_filter_condition("on_track", facts), 1).else_(0).as_("on_track"),
		Case().when(_batch_filter_condition("at_risk", facts), 1).else_(0).as_("at_risk"),
		Payment.name.as_("payment"),
		Payment.payment_received,
		Payment.amount,
		Payment.currency,
		Enrollment.creation.as_("enrolled_on"),
	)
	return query, fields, Enrollment


def _course_progress_by_member(context: frappe._dict, members: list[str]) -> dict:
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	rows = (
		frappe.qb.from_(Enrollment)
		.select(Enrollment.member, Enrollment.course, fn.Max(Enrollment.progress).as_("progress"))
		.where(_isin(Enrollment.course, context.course_names) & _isin(Enrollment.member, members))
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


def _batch_student_row(row: frappe._dict, context: frappe._dict, progress: dict) -> dict:
	courses = len(context.courses)
	has_payment = bool(row.payment)
	return {
		"enrollment": row.enrollment,
		"username": row.username,
		"member_name": row.member_name,
		"member_image": row.member_image,
		"email": row.email,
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
		"certificate": row.certificate,
		"on_track": bool(row.on_track),
		"at_risk": bool(row.at_risk),
		"track": _track(row, courses),
		"payment_status": _payment_status(row),
		"amount": flt(row.amount) if has_payment else None,
		"currency": row.currency if has_payment else None,
		"last_active": row.last_active,
		"enrolled_on": row.enrolled_on,
	}
