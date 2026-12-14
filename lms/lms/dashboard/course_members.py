"""Who is in a course and how each is doing: the queries every course dashboard view reads."""

import datetime
from typing import Any

import frappe
from frappe import _
from frappe.query_builder import Case
from frappe.utils import add_days, cint, flt, now_datetime
from pypika import functions as fn
from pypika.queries import QueryBuilder, Table
from pypika.terms import Criterion, Field, ValueWrapper

from lms.lms.access.course import can_author_course
from lms.lms.dashboard.common import INACTIVE_AFTER_DAYS, _payment_status, _student_email, _student_search
from lms.lms.student_view import learner_condition

ACTIVE_WINDOW_DAYS = 7


def _enrollment_facts(course: str, lessons: list[str]) -> tuple[QueryBuilder, frappe._dict]:
	"""The course's enrollments joined to each member's certificate, lessons completed and last activity."""
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	certificates = _certificates_by_member(course)
	activity = _last_activity_by_member(course)
	requests = _certificate_requests_by_member(course)
	query = (
		frappe.qb.from_(Enrollment)
		.left_join(certificates)
		.on(certificates.member == Enrollment.member)
		.left_join(activity)
		.on(activity.member == Enrollment.member)
		.left_join(requests)
		.on(requests.member == Enrollment.member)
		.where((Enrollment.course == course) & learner_condition(Enrollment))
	)
	lessons_completed = ValueWrapper(0)
	# When the student finished: the certificate's issue date, else when the last lesson was completed.
	finished_at = Case().when(certificates.certificate.isnotnull(), certificates.issued_on)
	if lessons:
		per_member = _lessons_completed_query(course, lessons).as_("per_member")
		query = query.left_join(per_member).on(per_member.member == Enrollment.member)
		lessons_completed = fn.Coalesce(per_member.lessons_completed, 0)
		finished_at = finished_at.when(lessons_completed >= len(lessons), per_member.last_completed_at)

	facts = frappe._dict(
		enrollment=Enrollment,
		certificate=certificates.certificate,
		lessons_completed=lessons_completed,
		finished_at=finished_at,
		last_active=activity.last_active,
		requested_on=requests.requested_on,
		# A course with no lessons has nothing to finish: no count reaches 1.
		lessons_to_finish=max(len(lessons), 1),
	)
	return query, facts


def _course_students_query(
	course: str, lessons: list[str], stage: str | None, search: str | None
) -> tuple[QueryBuilder, tuple, Table]:
	"""The enrolled-students query with no select list, its row fields, and the enrollment table."""
	query, facts = _enrollment_facts(course, lessons)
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
		query = query.where(_stage_condition(stage, facts, now_datetime()))
	if search:
		query = query.where(_student_search(search, User, Enrollment))

	fields = (
		Enrollment.name.as_("enrollment"),
		Enrollment.member,
		fn.Coalesce(User.full_name, Enrollment.member_name).as_("member_name"),
		fn.Coalesce(User.user_image, Enrollment.member_image).as_("member_image"),
		User.username,
		_student_email(User),
		facts.lessons_completed.as_("lessons_completed"),
		facts.last_active.as_("last_active"),
		facts.certificate.as_("certificate"),
		Payment.name.as_("payment"),
		Payment.payment_received,
		Payment.amount,
		Payment.currency,
		Enrollment.creation.as_("enrolled_on"),
		# A course built with AI scores each learner and records when they passed.
		Enrollment.score,
		Enrollment.passed_on,
	)
	return query, fields, Enrollment


def _check_dashboard_access(course: str) -> None:
	if not can_author_course(course):
		frappe.throw(
			_("Only this course's instructors and Moderators can see its dashboard."),
			frappe.PermissionError,
			title=_("Not permitted"),
		)


def _course_lesson_names(course: str) -> list[str]:
	LessonReference = frappe.qb.DocType("Lesson Reference")
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	return (
		frappe.qb.from_(LessonReference)
		.join(ChapterReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.select(LessonReference.lesson)
		.distinct()
		.where((ChapterReference.parent == course) & (ChapterReference.parenttype == "LMS Course"))
		.run(pluck=True)
	)


def _course_has_evaluation(course: str) -> bool:
	return bool(frappe.db.get_value("LMS Course", course, "evaluation"))


def _certificate_requests_by_member(course: str) -> QueryBuilder:
	Request = frappe.qb.DocType("LMS Certificate Request")
	return (
		frappe.qb.from_(Request)
		.select(Request.member, fn.Max(Request.date).as_("requested_on"))
		.where((Request.course == course) & (Request.status != "Cancelled"))
		.groupby(Request.member)
		.as_("requests")
	)


def _certificates_by_member(course: str) -> QueryBuilder:
	Certificate = frappe.qb.DocType("LMS Certificate")
	return (
		frappe.qb.from_(Certificate)
		.select(
			Certificate.member,
			fn.Max(Certificate.name).as_("certificate"),
			fn.Min(Certificate.issue_date).as_("issued_on"),
		)
		.where(Certificate.course == course)
		.groupby(Certificate.member)
		.as_("certificates")
	)


def _activity_events(course: str, since: datetime.date | None = None) -> Any:
	"""(member, at) for every lesson visit, quiz attempt and assignment submission in the course,
	from `since` on when given: each branch filters before the union is built."""
	Progress = frappe.qb.DocType("LMS Course Progress")
	Quiz = frappe.qb.DocType("LMS Quiz Submission")
	Assignment = frappe.qb.DocType("LMS Assignment Submission")

	def branch(table: Table, at: Field) -> QueryBuilder:
		query = frappe.qb.from_(table).select(table.member, at.as_("at")).where(table.course == course)
		return query.where(at >= since) if since else query

	return (
		branch(Progress, Progress.modified)
		.union_all(branch(Quiz, Quiz.creation))
		.union_all(branch(Assignment, Assignment.creation))
		.as_("events")
	)


def _last_activity_by_member(course: str) -> QueryBuilder:
	events = _activity_events(course)
	return (
		frappe.qb.from_(events)
		.select(events.member, fn.Max(events.at).as_("last_active"))
		.groupby(events.member)
		.as_("activity")
	)


def _stage_condition(stage: str, facts: frappe._dict, now: datetime.datetime) -> Criterion:
	"""SQL twin of `_stage`, plus the `inactive` and funnel filters."""
	if stage == "active":
		return facts.last_active >= add_days(now, -ACTIVE_WINDOW_DAYS)
	certified = facts.certificate.isnotnull()
	if stage == "certified":
		return certified
	lessons_completed = facts.lessons_completed
	if stage == "started":
		return certified | (lessons_completed > 0)
	if stage == "halfway":
		return certified | (lessons_completed * 2 >= facts.lessons_to_finish)
	if stage == "finished":
		return certified | (lessons_completed >= facts.lessons_to_finish)
	if stage == "evaluation_requested":
		return certified | ((lessons_completed >= facts.lessons_to_finish) & facts.requested_on.isnotnull())
	finished = lessons_completed >= facts.lessons_to_finish
	if stage == "completed":
		return certified.negate() & finished
	if stage == "not_started":
		return certified.negate() & (lessons_completed == 0)
	in_progress = certified.negate() & (lessons_completed > 0) & finished.negate()
	if stage == "in_progress":
		return in_progress
	# A student in progress has completed a lesson, which is itself an activity, so
	# `last_active` is never null here.
	return in_progress & (facts.last_active < add_days(now, -INACTIVE_AFTER_DAYS))


def _stage(lessons_completed: int, total_lessons: int, certificate: str | None) -> str:
	if certificate:
		return "certified"
	if total_lessons and lessons_completed >= total_lessons:
		return "completed"
	if lessons_completed <= 0:
		return "not_started"
	return "in_progress"


def _lessons_completed_query(course: str, lessons: list[str]) -> QueryBuilder:
	Progress = frappe.qb.DocType("LMS Course Progress")
	return (
		frappe.qb.from_(Progress)
		.select(
			Progress.member,
			fn.Count(Progress.lesson).distinct().as_("lessons_completed"),
			fn.Max(Progress.creation).as_("last_completed_at"),
		)
		.where((Progress.course == course) & (Progress.status == "Complete") & Progress.lesson.isin(lessons))
		.groupby(Progress.member)
	)


def _scored(course: str) -> set[str] | None:
	"""Who has a score in a course built with AI; None for any other course."""
	if not frappe.db.get_value("LMS Course", course, "built_with_ai"):
		return None
	from lms.lms.ai.course_learning import scored_members

	return scored_members(course)


def _student_row(row: frappe._dict, total_lessons: int, scored: set[str] | None = None) -> dict:
	payment_status = _payment_status(row)
	has_payment = bool(row.payment)
	lessons_completed = cint(row.lessons_completed)

	return {
		"enrollment": row.enrollment,
		"username": row.username,
		"member_name": row.member_name,
		"member_image": row.member_image,
		"email": row.email,
		"progress": flt(lessons_completed * 100 / total_lessons, 2) if total_lessons else 0.0,
		"lessons_completed": lessons_completed,
		"stage": _stage(lessons_completed, total_lessons, row.certificate),
		"certificate": row.certificate,
		"payment_status": payment_status,
		"amount": flt(row.amount) if has_payment else None,
		"currency": row.currency if has_payment else None,
		"last_active": row.last_active,
		"enrolled_on": row.enrolled_on,
		# A 0 from a learner with nothing graded yet is no score; a 0 they earned is.
		"score": None
		if row.score is None or (scored is not None and row.member not in scored)
		else cint(row.score),
		"passed_on": row.passed_on,
	}
