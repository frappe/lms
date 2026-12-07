# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Who may read and review assessment submissions and a member's learning activity."""

import frappe
from frappe.query_builder import Bracket
from pypika import functions as fn
from pypika.terms import LiteralValue

from lms.lms.access.assessment import (
	ASSESSMENT_DOCTYPES,
	LEGACY_STAMP_DOCTYPES,
	_author_only_courses,
	_authored_condition,
	_course_placements,
	_enrolled_in,
	_evaluated_courses,
	_graded_courses,
	_is_unrestricted,
	_running_batches,
)
from lms.lms.access.authored import is_content_author, role_parents
from lms.lms.access.batch import _taught
from lms.lms.access.course import render_condition
from lms.lms.people import GRADER

# doctype -> (the assessment doctype it answers, the field naming it).
SUBMISSION_ASSESSMENT_FIELDS = {
	"LMS Quiz Submission": ("LMS Quiz", "quiz"),
	"LMS Assignment Submission": ("LMS Assignment", "assignment"),
	"LMS Programming Exercise Submission": ("LMS Programming Exercise", "exercise"),
}


def _assessment_submission_query_conditions(doctype: str, user: str | None = None) -> str:
	"""SQL mirror of :func:`assessment_submission_has_permission`: own submissions,
	every submission of an assessment the caller authors, and the submissions of
	students enrolled in a course or batch the caller teaches that places it."""
	assessment_doctype, field = SUBMISSION_ASSESSMENT_FIELDS[doctype]
	user = user or frappe.session.user
	if _is_unrestricted(user):
		return ""
	submission = frappe.qb.DocType(doctype)
	assessment = frappe.qb.DocType(assessment_doctype)
	authored = (
		frappe.qb.from_(assessment)
		.select(assessment.name)
		.where(_authored_condition(assessment_doctype, assessment, user))
	)
	condition = (submission.member == LiteralValue(frappe.db.escape(user))) | getattr(submission, field).isin(
		authored
	)
	for reviewable in _reviewable_submissions(doctype, assessment_doctype, field, user):
		condition = condition | submission.name.isin(reviewable)
	return render_condition(Bracket(condition))


def _reviewable_submissions(doctype: str, assessment_doctype: str, field: str, user: str) -> list:
	"""One subquery of submission names per way a placement reaches the submitting
	member: through a course `user` teaches or evaluates, or a batch `user` instructs
	or evaluates."""
	queries = [_through_a_lesson_placement(doctype, assessment_doctype, field, user)]
	if assessment_doctype == "LMS Quiz":
		queries.append(_through_a_quiz_id_placement(doctype, user))
	if assessment_doctype in LEGACY_STAMP_DOCTYPES:
		queries.append(_through_a_legacy_stamp(doctype, assessment_doctype, field, user))
	queries.append(_through_a_batch(doctype, assessment_doctype, field, user))
	for evaluated in (_evaluated_batch_course_submissions, _evaluated_course_submissions):
		queries.append(
			_through_a_lesson_placement(
				doctype, assessment_doctype, field, user, staff=evaluated, student_visible_only=True
			)
		)
		if assessment_doctype == "LMS Quiz":
			queries.append(_through_a_quiz_id_placement(doctype, user, staff=evaluated))
	return queries


def _taught_course_submissions(doctype: str, user: str):
	"""The submissions whose member is enrolled in a course `user` teaches, with the
	enrolment joined in for the placement joins to match against. Aliased, since
	it nests inside a query on the same table."""
	reviewed = frappe.qb.DocType(doctype).as_("reviewed")
	enrollment = frappe.qb.DocType("LMS Enrollment")
	query = (
		frappe.qb.from_(reviewed)
		.join(enrollment)
		.on(enrollment.member == reviewed.member)
		.select(reviewed.name)
		.where(enrollment.course.isin(_taught("LMS Course", user)))
	)
	return query, reviewed, enrollment.course


def _evaluated_batch_course_submissions(doctype: str, user: str):
	"""The submissions whose member is enrolled in a batch `user` is a Grader of,
	with each of its Batch Course rows' course for the placement joins."""
	reviewed = frappe.qb.DocType(doctype).as_("reviewed")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	batch_course = frappe.qb.DocType("Batch Course")
	batch = frappe.qb.DocType("LMS Batch")
	query = (
		frappe.qb.from_(reviewed)
		.join(enrollment)
		.on(enrollment.member == reviewed.member)
		.join(batch_course)
		.on(
			(batch_course.parent == enrollment.batch)
			& (batch_course.parenttype == "LMS Batch")
			& batch_course.parent.isin(role_parents("LMS Batch", GRADER, user))
		)
		.join(batch)
		.on(batch.name == batch_course.parent)
		.select(reviewed.name)
	)
	return query, reviewed, batch_course.course


def _evaluated_course_submissions(doctype: str, user: str):
	"""The submissions whose member is enrolled in a course `user` is a Grader of,
	with the enrolment's course for the placement joins."""
	reviewed = frappe.qb.DocType(doctype).as_("reviewed")
	enrollment = frappe.qb.DocType("LMS Enrollment")
	course = frappe.qb.DocType("LMS Course")
	query = (
		frappe.qb.from_(reviewed)
		.join(enrollment)
		.on(enrollment.member == reviewed.member)
		.join(course)
		.on((course.name == enrollment.course) & course.name.isin(role_parents("LMS Course", GRADER, user)))
		.select(reviewed.name)
	)
	return query, reviewed, enrollment.course


def _through_a_lesson_placement(
	doctype: str,
	assessment_doctype: str,
	field: str,
	user: str,
	*,
	staff=_taught_course_submissions,
	student_visible_only: bool = False,
):
	query, reviewed, course = staff(doctype, user)
	la = frappe.qb.DocType("LMS Lesson Assessment")
	cl = frappe.qb.DocType("Course Lesson")
	cc = frappe.qb.DocType("Course Chapter")
	query = (
		query.join(la)
		.on(
			(la.assessment_name == getattr(reviewed, field))
			& (la.assessment_type == LiteralValue(frappe.db.escape(assessment_doctype)))
			& (la.parenttype == "Course Lesson")
		)
		.join(cl)
		.on(cl.name == la.parent)
		.join(cc)
		.on((cc.name == cl.chapter) & (cc.course == course))
	)
	return query.where(la.instructor_only == 0) if student_visible_only else query


def _through_a_quiz_id_placement(doctype: str, user: str, *, staff=_taught_course_submissions):
	query, reviewed, course = staff(doctype, user)
	cl = frappe.qb.DocType("Course Lesson")
	cc = frappe.qb.DocType("Course Chapter")
	return (
		query.join(cl)
		.on(cl.quiz_id == reviewed.quiz)
		.join(cc)
		.on((cc.name == cl.chapter) & (cc.course == course))
	)


def _through_a_legacy_stamp(doctype: str, assessment_doctype: str, field: str, user: str):
	"""Mirrors :func:`_add_legacy_stamp_course`: the stamped lesson's course wins
	whenever it resolves, the stamped course is the fallback."""
	query, reviewed, course = _taught_course_submissions(doctype, user)
	assessment = frappe.qb.DocType(assessment_doctype)
	query = query.join(assessment).on(assessment.name == getattr(reviewed, field))
	if assessment_doctype != "LMS Quiz":
		return query.where(assessment.course == course)
	cl = frappe.qb.DocType("Course Lesson")
	cc = frappe.qb.DocType("Course Chapter")
	return (
		query.left_join(cl)
		.on(cl.name == assessment.lesson)
		.left_join(cc)
		.on(cc.name == cl.chapter)
		.where(fn.Coalesce(cc.course, assessment.course) == course)
	)


def _through_a_batch(doctype: str, assessment_doctype: str, field: str, user: str):
	reviewed = frappe.qb.DocType(doctype).as_("reviewed")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	la = frappe.qb.DocType("LMS Assessment")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(reviewed)
		.join(enrollment)
		.on(enrollment.member == reviewed.member)
		.join(la)
		.on(
			(la.parent == enrollment.batch)
			& (la.assessment_type == LiteralValue(frappe.db.escape(assessment_doctype)))
			& (la.assessment_name == getattr(reviewed, field))
		)
		.join(batch)
		.on(batch.name == la.parent)
		.select(reviewed.name)
		.where(
			enrollment.batch.isin(_taught("LMS Batch", user))
			| enrollment.batch.isin(role_parents("LMS Batch", GRADER, user))
		)
	)


def assessment_submission_has_permission(doc, ptype: str | None = None, user: str | None = None) -> bool:
	"""Doc half of the submission pair: a submission belongs to its own member, to
	the assessment's authors, and to staff of a course or batch that places the
	assessment and that the member is enrolled in.

	Matches course_record_has_permission's stored-vs-submitted handling: `member`
	must match in both the stored row and the value being saved, since reading only
	the in-memory one would let a save claim someone else's row by naming them.
	A reviewer must reach every stored and submitted (assessment, member) pair, so
	repointing either field cannot borrow rights over a row they do not reach.
	"""
	if doc is None or doc.get("__islocal") or not doc.get("name"):
		return True
	user = user or frappe.session.user
	if _is_unrestricted(user):
		return True
	mapping = SUBMISSION_ASSESSMENT_FIELDS.get(doc.doctype)
	if not mapping:
		return False
	assessment_doctype, field = mapping
	stored = frappe.db.get_value(doc.doctype, doc.name, ["member", field], as_dict=True)
	if not stored:
		return False
	if stored.member == user and doc.get("member") == user:
		return True
	if not stored.get(field):
		return False
	assessments = {stored.get(field), doc.get(field) or stored.get(field)}
	members = {stored.member, doc.get("member") or stored.member}
	return all(
		can_review_submission(assessment_doctype, name, member, user=user)
		for name in assessments
		for member in members
	)


def can_view_member_activity(member: str | None, *, user: str | None = None) -> bool:
	"""Whether `user` may read `member`'s learning activity: the member themselves,
	a site administrator or Moderator, or staff of a course or batch the member is
	enrolled in. The same reach the list API gives them over the member's records."""
	if not member:
		return False
	user = user or frappe.session.user
	if user == member or _is_unrestricted(user):
		return True
	return _member_in_a_taught_course(member, user) or _member_in_a_staffed_batch(member, user)


def _member_in_a_taught_course(member: str, user: str) -> bool:
	"""One query: the courses `user` teaches stay a subquery."""
	enrollment = frappe.qb.DocType("LMS Enrollment")
	return bool(
		frappe.qb.from_(enrollment)
		.select(enrollment.name)
		.where(
			(enrollment.member == LiteralValue(frappe.db.escape(member)))
			& enrollment.course.isin(_taught("LMS Course", user))
		)
		.limit(1)
		.run()
	)


def _member_in_a_staffed_batch(member: str, user: str, batches: list | None = None) -> bool:
	"""Whether `member` is enrolled in a batch `user` instructs or grades, among
	`batches` when given. One query: the staffed batches are subqueries."""
	if batches is not None and not batches:
		return False
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	staffed = enrollment.batch.isin(_taught("LMS Batch", user)) | enrollment.batch.isin(
		role_parents("LMS Batch", GRADER, user)
	)
	query = (
		frappe.qb.from_(enrollment)
		.select(enrollment.name)
		.where((enrollment.member == LiteralValue(frappe.db.escape(member))) & staffed)
	)
	if batches is not None:
		query = query.where(enrollment.batch.isin(batches))
	return bool(query.limit(1).run())


def can_review_submission(doctype: str, name: str, member: str, *, user: str | None = None) -> bool:
	"""Whether `user` may read and grade `member`'s work on this assessment: its
	authors, or staff of a course or batch that places it and that `member` is
	enrolled in."""
	if doctype not in ASSESSMENT_DOCTYPES or not name or not member:
		return False
	user = user or frappe.session.user
	if _is_unrestricted(user) or is_content_author(doctype, name, user):
		return True
	return (
		_course_staff_reach(doctype, name, member, user)
		or _batch_staff_reach(doctype, name, member, user)
		or _batch_course_evaluator_reach(doctype, name, member, user)
		or _course_evaluator_reach(doctype, name, member, user)
	)


def _course_staff_reach(doctype: str, name: str, member: str, user: str) -> bool:
	courses = set(_course_placements(doctype, name)) | _author_only_courses(doctype, name)
	if not courses:
		return False
	instructor = frappe.qb.DocType("Course Instructor")
	taught = set(_taught("LMS Course", user).where(instructor.parent.isin(courses)).run(pluck=True))
	return bool(_enrolled_in(taught, member))


def _batch_staff_reach(doctype: str, name: str, member: str, user: str) -> bool:
	return _member_in_a_staffed_batch(member, user, _running_batches(doctype, name))


def _batch_course_evaluator_reach(doctype: str, name: str, member: str, user: str) -> bool:
	"""`user` grades a batch `member` is enrolled in that runs a course whose
	student-visible lesson places this assessment."""
	courses = set(_course_placements(doctype, name))
	if not courses:
		return False
	batch_course = frappe.qb.DocType("Batch Course")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	return bool(
		_evaluated_courses(user)
		.join(enrollment)
		.on(enrollment.batch == batch_course.parent)
		.where(
			batch_course.course.isin(courses) & (enrollment.member == LiteralValue(frappe.db.escape(member)))
		)
		.limit(1)
		.run()
	)


def _course_evaluator_reach(doctype: str, name: str, member: str, user: str) -> bool:
	"""`user` grades a course `member` is enrolled in whose student-visible lesson
	places this assessment."""
	courses = set(_course_placements(doctype, name))
	if not courses:
		return False
	return bool(_enrolled_in(_graded_courses(user, courses), member))
