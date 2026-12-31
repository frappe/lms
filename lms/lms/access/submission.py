# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Who may read and review assessment submissions and a member's learning activity."""

from collections.abc import Iterable

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from pypika import Tuple
from pypika.queries import QueryBuilder, Table
from pypika.terms import Criterion, LiteralValue, Term

from lms.lms.access.assessment_lists import authored_condition, is_unrestricted
from lms.lms.access.assessment_placements import course_placements, running_batches
from lms.lms.access.authored import role_parents
from lms.lms.access.batch import authored_batch_condition, taught_by
from lms.lms.access.course import render_condition
from lms.lms.people import GRADER, can_grade
from lms.lms.roles import Member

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
	in, and batches that run it and that `member` is enrolled in. The earliest enrollment
	first: a course that shares the assessment and enrolls `member` later takes over nothing."""
	assessment_doctype, _ = SUBMISSION_ASSESSMENT_FIELDS[doctype]
	return (
		enrolled_since("LMS Enrollment", "course", course_placements(assessment_doctype, assessment), member),
		enrolled_since(
			"LMS Batch Enrollment", "batch", running_batches(assessment_doctype, assessment), member
		),
	)


def enrolled_since(doctype: str, field: str, candidates: Iterable[str], member: str) -> list[str]:
	"""Those of `candidates` that `member` is enrolled in, by when they joined."""
	filters = {"member": member, field: ("in", list(candidates))}
	return (
		frappe.get_all(doctype, filters, pluck=field, order_by="creation asc, name asc") if candidates else []
	)


def set_submission_scope(doc: Document) -> None:
	"""Stamp a new submission with the course and batch it is reviewed in. Never
	taken from the request: the reviewer rules read these two fields."""
	field = SUBMISSION_ASSESSMENT_FIELDS[doc.doctype][1]
	courses, batches = get_submission_scope(doc.doctype, doc.get(field), doc.member)
	doc.course = courses[0] if courses else None
	doc.batch = batches[0] if batches else None


def submission_query_conditions(doctype: str, user: str | None = None) -> str:
	"""SQL mirror of :func:`assessment_submission_has_permission`."""
	user = user or frappe.session.user
	if is_unrestricted(user):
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
	if is_unrestricted(user):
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
	evaluators, and the batch's instructors and evaluators."""
	user = user or frappe.session.user
	if is_unrestricted(user):
		return True
	field = SUBMISSION_ASSESSMENT_FIELDS[doctype][1]
	columns = tuple(_literal(values.get(name)) for name in ("member", field, "course", "batch"))
	return bool(frappe.qb.select(LiteralValue("1")).where(_review_condition(doctype, columns, user)).run())


def require_grader(doc: Document) -> None:
	"""Only a reviewer of the submission grades it; their own, only where they are staff."""
	if doc.member == frappe.session.user:
		if not can_grade_own(doc.doctype, doc.as_dict()):
			frappe.throw(_("You cannot grade your own submission."), frappe.PermissionError)
		return
	# An LMS Instructor manages submissions but grades none.
	if not (can_grade() or Member().is_moderator):
		frappe.throw(_("Only evaluators can grade submissions."), frappe.PermissionError)
	if not can_review_submission(doc.doctype, doc.as_dict()):
		frappe.throw(_("You cannot grade this submission."), frappe.PermissionError)


def can_grade_own(doctype: str, values: dict) -> bool:
	"""Whether the caller may grade their own submission, given its assessment, `course` and
	`batch`: Moderators, and Instructors and Evaluators of the course and batch it was filed in
	and of every other they take the assessment in, or, when there is none, of all that place it.
	A course that shares it grants nothing over another's."""
	user = frappe.session.user
	if is_unrestricted(user):
		return True
	assessment_doctype, field = SUBMISSION_ASSESSMENT_FIELDS[doctype]
	assessment = values.get(field)
	courses, batches = get_submission_scope(doctype, assessment, user)
	courses += [values["course"]] if values.get("course") else []
	batches += [values["batch"]] if values.get("batch") else []
	if not (courses or batches):
		courses = course_placements(assessment_doctype, assessment)
		batches = running_batches(assessment_doctype, assessment)
	return bool(courses or batches) and all(
		is_staff_of_all(parent, set(names), user)
		for parent, names in (("LMS Course", courses), ("LMS Batch", batches))
	)


def is_staff_of_all(doctype: str, names: set[str], user: str) -> bool:
	"""Whether `user` is an Instructor or an Evaluator of each of these courses or batches."""
	staffed = set(taught_by(doctype, user).run(pluck=True)) | set(
		role_parents(doctype, GRADER, user).run(pluck=True)
	)
	return names <= staffed


def reviewed_submissions(doctype: str, user: str) -> QueryBuilder:
	"""Subquery of the `doctype` submissions `user` reviews. Callers skip it for
	unrestricted users, whom it would not narrow."""
	table = frappe.qb.DocType(doctype)
	field = SUBMISSION_ASSESSMENT_FIELDS[doctype][1]
	columns = (table.member, getattr(table, field), table.course, table.batch)
	return frappe.qb.from_(table).select(table.name).where(_review_condition(doctype, columns, user))


def open_to_caller(table: Table, doctype: str, member: str) -> Criterion:
	"""Which of `member`'s `doctype` submissions the caller sees: their own, those they review, and
	those of a batch they are staff of, whose dashboard all its staff read.
	An assessment two courses share does not show one course's staff the other's results."""
	user = frappe.session.user
	if user == member or is_unrestricted(user):
		return table.member == member
	batch = frappe.qb.DocType("LMS Batch")
	staffed = frappe.qb.from_(batch).select(batch.name).where(authored_batch_condition(batch.name, user))
	return (table.member == member) & (
		table.name.isin(reviewed_submissions(doctype, user))
		| table.batch.isin(staffed)
		| Tuple(table.course, table.member).isin(_batch_course_enrollments(staffed))
	)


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
			.where(authored_condition(assessment_doctype, authored, user))
		)
		| Tuple(course, member).isin(_course_staff_enrollments(user))
		| Tuple(course, member).isin(_batch_course_enrollments(role_parents("LMS Batch", GRADER, user)))
		| Tuple(batch, member).isin(_batch_staff_enrollments(user))
	)


def _course_staff_enrollments(user: str) -> QueryBuilder:
	"""(course, member) of every enrolment in a course `user` teaches, or grades for
	learners who do not take it in a batch: that batch's Graders grade those."""
	enrollment = frappe.qb.DocType("LMS Enrollment")
	evaluated = role_parents("LMS Course", GRADER, user)
	in_a_batch = _batch_courses(enrollment.member)
	return (
		frappe.qb.from_(enrollment)
		.select(enrollment.course, enrollment.member)
		.where(
			enrollment.course.isin(taught_by("LMS Course", user))
			| (enrollment.course.isin(evaluated) & enrollment.course.notin(in_a_batch))
		)
	)


def _batch_courses(member: Term) -> QueryBuilder:
	"""The courses `member` takes in a batch."""
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	batch_course = frappe.qb.DocType("Batch Course")
	return (
		frappe.qb.from_(enrollment)
		.join(batch_course)
		.on((batch_course.parent == enrollment.batch) & (batch_course.parenttype == "LMS Batch"))
		.select(batch_course.course)
		.where(enrollment.member == member)
	)


def _batch_course_enrollments(batches: QueryBuilder) -> QueryBuilder:
	"""(course, member) for each student and each course of `batches`."""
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
		.where(batch_course.parent.isin(batches) & (batch_course.parenttype == "LMS Batch"))
	)


def _batch_staff_enrollments(user: str) -> QueryBuilder:
	"""(batch, member) of every enrolment in a batch `user` instructs or grades."""
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(enrollment)
		.join(batch)
		.on(batch.name == enrollment.batch)
		.select(enrollment.batch, enrollment.member)
		.where(
			enrollment.batch.isin(taught_by("LMS Batch", user))
			| enrollment.batch.isin(role_parents("LMS Batch", GRADER, user))
		)
	)
