"""One subquery per fact about a batch's members: progress, attendance, certificates and so on."""

import datetime

import frappe
from frappe.query_builder import Case
from pypika import functions as fn
from pypika.queries import QueryBuilder
from pypika.terms import Term

from lms.lms.dashboard.batch_context import _isin
from lms.lms.dashboard.common import _count_where


def _member_course_progress(context: frappe._dict, roster: QueryBuilder) -> QueryBuilder:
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


def _member_attendance(context: frappe._dict, roster: QueryBuilder) -> QueryBuilder:
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	return (
		frappe.qb.from_(Participant)
		.select(Participant.member, fn.Count(Participant.live_class).distinct().as_("attended"))
		.where(_isin(Participant.live_class, context.held) & Participant.member.isin(roster))
		.groupby(Participant.member)
		.as_("attendance")
	)


def _member_certificates(batch: str) -> QueryBuilder:
	Certificate = frappe.qb.DocType("LMS Certificate")
	return (
		frappe.qb.from_(Certificate)
		.select(Certificate.member, fn.Max(Certificate.name).as_("certificate"))
		.where(Certificate.batch_name == batch)
		.groupby(Certificate.member)
		.as_("certificates")
	)


def _member_evaluations(batch: str) -> QueryBuilder:
	Evaluation = frappe.qb.DocType("LMS Certificate Evaluation")

	def any_with(status: str) -> Term:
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


def _member_requests(batch: str, today: datetime.date) -> QueryBuilder:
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


def _member_activity(context: frappe._dict, roster: QueryBuilder) -> QueryBuilder:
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


def _member_passes(context: frappe._dict, roster: QueryBuilder) -> QueryBuilder:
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
