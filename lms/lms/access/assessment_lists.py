"""Which quizzes, assignments and exercises a user's lists show, as SQL."""

import frappe
import frappe.share
from frappe.query_builder import Bracket
from pypika import functions as fn
from pypika.queries import QueryBuilder, Table
from pypika.terms import Criterion, LiteralValue

from lms.lms.access.assessment_placements import (
	ASSESSMENT_DOCTYPES,
	LEGACY_STAMP_DOCTYPES,
	_evaluated_courses,
)
from lms.lms.access.authored import role_parents
from lms.lms.access.batch import taught_by
from lms.lms.access.course import render_condition
from lms.lms.access.sharing import ALL_STAFF, shared_names
from lms.lms.people import GRADER
from lms.lms.roles import Member

# The empty-set spelling of "no assessment is administrable", for a subquery with
# no table to select from.
NO_ASSESSMENT_NAMES = "select null from dual where 1 = 0"


def assessment_query_conditions(doctype: str, user: str | None = None) -> str:
	"""``can_access_assessment`` as SQL (``can_administer_assessment`` for staff), for
	the list read a has_permission hook never sees. The sequential lesson lock is deliberately absent: it is not a
	WHERE fragment, so a locked assessment is listed and refused when opened."""
	if doctype not in ASSESSMENT_DOCTYPES:
		# "" is the list engine's spelling of "no restriction", so an ungated
		# doctype has to refuse rather than return the value that opens it.
		return "1 = 0"

	user = user or frappe.session.user
	if is_unrestricted(user):
		return ""
	assessment = frappe.qb.DocType(doctype)
	condition = _assessment_reach_condition(
		doctype, assessment, user, include_members=not Member(user).is_staff, include_evaluators=True
	)
	return render_condition(condition)


def administrable_assessment_names(doctype: str, user: str | None = None) -> str:
	"""``can_administer_assessment`` as SQL: a bare ``select`` of the assessments
	`user` may attach to a batch. No enrolled-member branch, same as
	:func:`can_administer_assessment`."""
	if doctype not in ASSESSMENT_DOCTYPES:
		return NO_ASSESSMENT_NAMES
	return administrable_assessments(doctype, user).get_sql()


def administrable_assessments(
	doctype: str, user: str | None = None, *, include_evaluators: bool = False
) -> QueryBuilder:
	"""``can_administer_assessment`` as a query selecting names, to embed as a subquery;
	``can_read_as_staff`` with `include_evaluators`."""
	assessment = frappe.qb.DocType(doctype)
	user = user or frappe.session.user
	query = frappe.qb.from_(assessment).select(assessment.name)
	if not is_unrestricted(user):
		query = query.where(
			_assessment_reach_condition(
				doctype, assessment, user, include_members=False, include_evaluators=include_evaluators
			)
		)
	return query


def is_unrestricted(user: str) -> bool:
	"""Whoever the assessment rule never narrows: a site administrator or a Moderator."""
	return Member(user).is_moderator


def _assessment_reach_condition(
	doctype: str, assessment: Table, user: str, *, include_members: bool, include_evaluators: bool = False
) -> Bracket:
	"""The reach sentence as one bracketed OR. The administer reading shares this
	builder with the access reading, just with the member branches left out, so
	the two cannot drift apart."""
	conditions = [authored_condition(doctype, assessment, user)]
	if Member(user).is_staff:
		conditions.append(assessment.general_access == ALL_STAFF)
		conditions.append(assessment.name.isin(shared_names(doctype, user)))
	conditions.extend(
		_course_conditions(
			doctype, assessment, user, include_members=include_members, include_evaluators=include_evaluators
		)
	)
	conditions.append(_batch_condition(doctype, assessment, user, include_members=include_members))
	combined = conditions[0]
	for condition in conditions[1:]:
		combined = combined | condition
	return Bracket(combined)


def authored_condition(doctype: str, assessment: Table, user: str) -> Criterion | None:
	"""SQL mirror of :func:`is_content_author`: a stored `authors` row naming
	`user`, or -- only when the row carries no `authors` rows at all -- its owner.
	Nothing once `user` is no longer staff."""
	if not Member(user).is_staff:
		return assessment.name.isnull()
	author = frappe.qb.DocType("LMS Content Author")
	named_doctype = LiteralValue(frappe.db.escape(doctype))
	named_field = LiteralValue(frappe.db.escape("authors"))
	member = LiteralValue(frappe.db.escape(user))

	def _authors_for(*extra: Criterion) -> QueryBuilder:
		query = (
			frappe.qb.from_(author)
			.select(author.parent)
			.where((author.parenttype == named_doctype) & (author.parentfield == named_field))
		)
		for condition in extra:
			query = query.where(condition)
		return query

	is_named_author = assessment.name.isin(_authors_for(author.author == member))
	has_no_authors = assessment.name.notin(_authors_for())
	return is_named_author | (has_no_authors & (assessment.owner == member))


def _course_conditions(
	doctype: str, assessment: Table, user: str, *, include_members: bool, include_evaluators: bool
) -> list:
	"""Every way a course reaches this assessment. Authoring sees a student
	placement, an instructor_only one and the legacy stamp -- all author-only.
	Enrolment sees only the student-visible placement."""
	# Each subquery gets its own `taught_by`/`_enrolled_courses` call rather than one
	# shared object: embedding the same query builder in several isin() clauses of
	# one tree is untested territory this module does not otherwise rely on.
	conditions = [
		_placed_in_a_lesson(doctype, assessment, taught_by("LMS Course", user), student_visible_only=False)
	]
	if doctype == "LMS Quiz":
		conditions.append(_placed_by_quiz_id(assessment, taught_by("LMS Course", user)))
	legacy = _legacy_stamp_condition(doctype, assessment, taught_by("LMS Course", user))
	if legacy is not None:
		conditions.append(legacy)

	if include_members:
		conditions.append(
			_placed_in_a_lesson(doctype, assessment, _enrolled_courses(user), student_visible_only=True)
		)
		if doctype == "LMS Quiz":
			conditions.append(_placed_by_quiz_id(assessment, _enrolled_courses(user)))
	if include_evaluators:
		conditions.append(
			_placed_in_a_lesson(doctype, assessment, _evaluated_courses(user), student_visible_only=True)
		)
		if doctype == "LMS Quiz":
			conditions.append(_placed_by_quiz_id(assessment, _evaluated_courses(user)))
	return conditions


def _enrolled_courses(user: str) -> QueryBuilder:
	"""The courses `user` is enrolled in, as a subquery."""
	enrollment = frappe.qb.DocType("LMS Enrollment")
	return (
		frappe.qb.from_(enrollment)
		.select(enrollment.course)
		.where(enrollment.member == LiteralValue(frappe.db.escape(user)))
	)


def _placed_in_a_lesson(
	doctype: str, assessment: Table, courses: QueryBuilder, *, student_visible_only: bool
) -> Criterion:
	"""Placement rows whose lesson resolves, through its chapter, into `courses` --
	never through Course Lesson.course, which is a stale copy-on-save mirror."""
	la = frappe.qb.DocType("LMS Lesson Assessment")
	cl = frappe.qb.DocType("Course Lesson")
	cc = frappe.qb.DocType("Course Chapter")
	subquery = (
		frappe.qb.from_(la)
		.join(cl)
		.on(cl.name == la.parent)
		.join(cc)
		.on(cc.name == cl.chapter)
		.select(la.assessment_name)
		.where(
			(la.parenttype == "Course Lesson")
			& (la.assessment_type == LiteralValue(frappe.db.escape(doctype)))
			& cc.course.isin(courses)
		)
	)
	if student_visible_only:
		subquery = subquery.where(la.instructor_only == 0)
	return assessment.name.isin(subquery)


def _placed_by_quiz_id(assessment: Table, courses: QueryBuilder) -> Criterion:
	"""Course Lesson.quiz_id, a hand-set field nothing auto-populates and a placement."""
	cl = frappe.qb.DocType("Course Lesson")
	cc = frappe.qb.DocType("Course Chapter")
	subquery = (
		frappe.qb.from_(cl)
		.join(cc)
		.on(cc.name == cl.chapter)
		.select(cl.quiz_id)
		.where(cc.course.isin(courses))
	)
	return assessment.name.isin(subquery)


def _legacy_stamp_condition(doctype: str, assessment: Table, courses: QueryBuilder) -> Criterion:
	"""The pre-placement-table stamp: the stamp's own lesson wins whenever it
	resolves, and the stamped course is only the fallback. None for a doctype
	with neither column."""
	if doctype not in LEGACY_STAMP_DOCTYPES:
		return None

	if doctype == "LMS Quiz":
		cl = frappe.qb.DocType("Course Lesson")
		cc = frappe.qb.DocType("Course Chapter")
		lesson_course = (
			frappe.qb.from_(cl)
			.join(cc)
			.on(cc.name == cl.chapter)
			.select(cc.course)
			.where(cl.name == assessment.lesson)
		)
		stamped_course = fn.Coalesce(lesson_course, assessment.course)
	else:
		# LMS Assignment has a course and no lesson: its course is author-picked,
		# so there was never a lesson stamp beside it to resolve through.
		stamped_course = assessment.course
	return stamped_course.isin(courses)


def _batch_condition(doctype: str, assessment: Table, user: str, *, include_members: bool) -> Criterion:
	"""Batches running this assessment, for their instructors, tagged evaluators
	and (when include_members) enrolled students. Joined against LMS Batch, like
	:func:`running_batches`, so a deleted batch's stray LMS Assessment row --
	or a Batch Course/LMS Batch Enrollment row left behind with it -- grants
	nothing here either."""
	la = frappe.qb.DocType("LMS Assessment")
	batch = frappe.qb.DocType("LMS Batch")
	reach = la.parent.isin(taught_by("LMS Batch", user)) | la.parent.isin(
		role_parents("LMS Batch", GRADER, user)
	)
	if include_members:
		enrollment = frappe.qb.DocType("LMS Batch Enrollment")
		member_batches = (
			frappe.qb.from_(enrollment)
			.select(enrollment.batch)
			.where(enrollment.member == LiteralValue(frappe.db.escape(user)))
		)
		reach = reach | la.parent.isin(member_batches)

	subquery = (
		frappe.qb.from_(la)
		.join(batch)
		.on(batch.name == la.parent)
		.select(la.assessment_name)
		.where((la.assessment_type == LiteralValue(frappe.db.escape(doctype))) & reach)
	)
	return assessment.name.isin(subquery)
