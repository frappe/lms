# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Who may read and review assessment submissions and a member's learning activity."""

import frappe
from frappe.model.document import Document
from frappe.query_builder import Bracket
from pypika import Tuple
from pypika.terms import LiteralValue, Term

from lms.lms.access.assessment import (
	_authored_condition,
	_course_placements,
	_enrolled_in,
	_is_unrestricted,
	_running_batches,
)
from lms.lms.access.authored import role_parents
from lms.lms.access.batch import _taught
from lms.lms.access.course import render_condition
from lms.lms.people import GRADER

# doctype -> (the assessment doctype it answers, the field naming it).
SUBMISSION_ASSESSMENT_FIELDS = {
	"LMS Quiz Submission": ("LMS Quiz", "quiz"),
	"LMS Assignment Submission": ("LMS Assignment", "assignment"),
	"LMS Programming Exercise Submission": ("LMS Programming Exercise", "exercise"),
}

# The only submission its member edits after filing; the others are written by the server.
MEMBER_EDITED = ("LMS Assignment Submission",)
MEMBER_ONLY_READS = ("write", "delete")


def get_submission_scope(doctype: str, assessment: str, member: str) -> tuple[list, list]:
	"""The courses and batches a submission by `member` can be reviewed in: courses
	whose student-visible lesson places the assessment and that `member` is enrolled
	in, and batches that run it and that `member` is enrolled in. Sorted, so the
	first of each is a stable pick."""
	assessment_doctype, _ = SUBMISSION_ASSESSMENT_FIELDS[doctype]
	courses = _enrolled_in(set(_course_placements(assessment_doctype, assessment)), member)
	running = _running_batches(assessment_doctype, assessment)
	batches = (
		frappe.get_all("LMS Batch Enrollment", {"member": member, "batch": ("in", running)}, pluck="batch")
		if running
		else []
	)
	return sorted(courses), sorted(set(batches))


def set_submission_scope(doc: Document) -> None:
	"""Stamp a new submission with the course and batch it is reviewed in. Never
	taken from the request: the reviewer rules read these two fields."""
	field = SUBMISSION_ASSESSMENT_FIELDS[doc.doctype][1]
	courses, batches = get_submission_scope(doc.doctype, doc.get(field), doc.member)
	doc.course = courses[0] if courses else None
	doc.batch = batches[0] if batches else None


def _assessment_submission_query_conditions(doctype: str, user: str | None = None) -> str:
	"""SQL mirror of :func:`assessment_submission_has_permission`."""
	user = user or frappe.session.user
	if _is_unrestricted(user):
		return ""
	table = frappe.qb.DocType(doctype)
	field = SUBMISSION_ASSESSMENT_FIELDS[doctype][1]
	columns = (table.member, getattr(table, field), table.course, table.batch)
	own = table.member == LiteralValue(frappe.db.escape(user))
	return render_condition(Bracket(own | _review_condition(doctype, columns, user)))


def assessment_submission_has_permission(
	doc: Document | None, ptype: str | None = None, user: str | None = None
) -> bool:
	"""A submission belongs to its member and to its reviewers, judged on the stored
	row: `member`, the assessment, `course` and `batch` are set only once."""
	if doc is None or doc.get("__islocal") or not doc.get("name"):
		return True
	user = user or frappe.session.user
	if _is_unrestricted(user):
		return True
	field = SUBMISSION_ASSESSMENT_FIELDS[doc.doctype][1]
	stored = frappe.db.get_value(doc.doctype, doc.name, ["member", field, "course", "batch"], as_dict=True)
	if not stored:
		return False
	if stored.member == user and (doc.doctype in MEMBER_EDITED or ptype not in MEMBER_ONLY_READS):
		return True
	return can_review_submission(doc.doctype, stored, user=user)


def can_review_submission(doctype: str, values: dict, *, user: str | None = None) -> bool:
	"""Whether `user` reviews a submission with these `member`, assessment, `course`
	and `batch` values: the assessment's authors, the course's instructors and
	Graders, and the batch's instructors and Graders."""
	user = user or frappe.session.user
	if _is_unrestricted(user):
		return True
	field = SUBMISSION_ASSESSMENT_FIELDS[doctype][1]
	columns = tuple(_literal(values.get(name)) for name in ("member", field, "course", "batch"))
	return bool(frappe.qb.select(LiteralValue("1")).where(_review_condition(doctype, columns, user)).run())


def _literal(value: str | None) -> LiteralValue:
	return LiteralValue(frappe.db.escape(value) if value else "NULL")


def _review_condition(doctype: str, columns: tuple[Term, ...], user: str) -> Bracket:
	"""`columns` are the submission's member, assessment, course and batch: its
	table's columns for a list, literals for one row."""
	member, assessment, course, batch = columns
	assessment_doctype = SUBMISSION_ASSESSMENT_FIELDS[doctype][0]
	authored = frappe.qb.DocType(assessment_doctype)
	return Bracket(
		assessment.isin(
			frappe.qb.from_(authored)
			.select(authored.name)
			.where(_authored_condition(assessment_doctype, authored, user))
		)
		| Tuple(course, member).isin(_course_staff_enrollments(user))
		| Tuple(course, member).isin(_batch_course_evaluator_enrollments(user))
		| Tuple(batch, member).isin(_batch_staff_enrollments(user))
	)


def _course_staff_enrollments(user: str):
	"""(course, member) of every enrolment in a course `user` teaches or grades."""
	enrollment = frappe.qb.DocType("LMS Enrollment")
	evaluated = role_parents("LMS Course", GRADER, user)
	return (
		frappe.qb.from_(enrollment)
		.select(enrollment.course, enrollment.member)
		.where(enrollment.course.isin(_taught("LMS Course", user)) | enrollment.course.isin(evaluated))
	)


def _batch_course_evaluator_enrollments(user: str):
	"""(course, member) for each batch student and each course of a batch `user` grades."""
	batch_course = frappe.qb.DocType("Batch Course")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(batch_course)
		.join(batch)
		.on(batch.name == batch_course.parent)
		.join(enrollment)
		.on(enrollment.batch == batch_course.parent)
		.select(batch_course.course, enrollment.member)
		.where(
			batch_course.parent.isin(role_parents("LMS Batch", GRADER, user))
			& (batch_course.parenttype == "LMS Batch")
		)
	)


def _batch_staff_enrollments(user: str):
	"""(batch, member) of every enrolment in a batch `user` instructs or grades."""
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(enrollment)
		.join(batch)
		.on(batch.name == enrollment.batch)
		.select(enrollment.batch, enrollment.member)
		.where(
			enrollment.batch.isin(_taught("LMS Batch", user))
			| enrollment.batch.isin(role_parents("LMS Batch", GRADER, user))
		)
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


def _member_in_a_staffed_batch(member: str, user: str) -> bool:
	"""Whether `member` is enrolled in a batch `user` instructs or grades. One query:
	the staffed batches are subqueries."""
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	staffed = enrollment.batch.isin(_taught("LMS Batch", user)) | enrollment.batch.isin(
		role_parents("LMS Batch", GRADER, user)
	)
	return bool(
		frappe.qb.from_(enrollment)
		.select(enrollment.name)
		.where((enrollment.member == LiteralValue(frappe.db.escape(member))) & staffed)
		.limit(1)
		.run()
	)
