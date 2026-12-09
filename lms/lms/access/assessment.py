# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Who may read, administer and author LMS Quiz, LMS Assignment and LMS Programming Exercise,
and the endpoints that show and change their authors and shares."""

import frappe
import frappe.share
from frappe import _
from frappe.query_builder import Bracket
from pypika import functions as fn
from pypika.terms import LiteralValue

from lms.lms.access.authored import is_content_author, role_parents, stored_authors
from lms.lms.access.batch import taught_by
from lms.lms.access.course import render_condition
from lms.lms.access.lesson import get_locked_lessons, resolve_lesson_course
from lms.lms.access.sharing import (
	ALL_STAFF,
	AssessmentAccess,
	get_access,
	is_open_to_staff,
	set_access,
	shared_names,
)
from lms.lms.people import GRADER
from lms.lms.roles import Member

# Doctypes an assessment placement can name; anything else is refused outright.
ASSESSMENT_DOCTYPES = ("LMS Quiz", "LMS Assignment", "LMS Programming Exercise")

# Doctypes carrying a pre-placement-table course stamp. LMS Programming Exercise
# has no course field at all.
LEGACY_STAMP_DOCTYPES = ("LMS Quiz", "LMS Assignment")

# The empty-set spelling of "no assessment is administrable", for a subquery with
# no table to select from.
NO_ASSESSMENT_NAMES = "select null from dual where 1 = 0"


def can_access_assessment(doctype: str, name: str, *, user: str | None = None) -> bool:
	"""Who may read an assessment: its author, staff it is shared or open with, a course
	that places it, or a batch that runs it. Enrolled members are further gated by the sequential lesson lock,
	which :func:`assessment_query_conditions` cannot express."""
	return _assessment_answer(doctype, name, user, include_members=True)


def can_administer_assessment(doctype: str, name: str, *, user: str | None = None) -> bool:
	"""``can_access_assessment`` without the enrolled-member branches: who may use it
	as staff, such as attaching it to a batch. Never decides a write
	(:func:`can_author_assessment`) or a submission read (:func:`can_review_submission`)."""
	return _assessment_answer(doctype, name, user, include_members=False)


def can_read_as_staff(doctype: str, name: str, *, user: str | None = None) -> bool:
	"""``can_access_assessment`` without enrolment: the REST read of LMS Instructors and
	LMS Evaluators, who keep their course-evaluator reach. LMS learner methods call
	``can_access_assessment`` so enrolled staff still take the assessment there."""
	return _assessment_answer(doctype, name, user, include_members=False, include_evaluators=True)


def can_author_assessment(doctype: str, name: str, *, user: str | None = None) -> bool:
	"""Who may change an assessment: its `authors`, a Moderator or a site admin.
	Placing it in a lesson or a batch never counts."""
	user = user or frappe.session.user
	return is_unrestricted(user) or is_content_author(doctype, name, user)


def unplaceable_assessments(placements: set, user: str | None = None) -> set:
	"""The (doctype, name) pairs in `placements` that `user` may not place in a
	lesson: those they cannot already administer. One query per doctype."""
	user = user or frappe.session.user
	if is_unrestricted(user):
		return set()
	by_doctype: dict[str, set] = {}
	for doctype, name in placements:
		by_doctype.setdefault(doctype, set()).add(name)
	refused = set()
	for doctype, names in by_doctype.items():
		usable = set(frappe.db.sql_list(administrable_assessment_names(doctype, user)))
		refused |= {(doctype, name) for name in names - usable}
	return refused


# The ptypes that read an assessment rather than author it, matching Course Lesson's
# own hook. Everything else -- write, delete, share, export, report, email -- is the
# authors' alone, so a course or batch that places it reaches the content and nothing more.
ASSESSMENT_READ_PTYPES = ("read", "select", "print")


def can_access_quiz(quiz: str, *, user: str | None = None) -> bool:
	"""Who may read a quiz's questions and answers, for the two whitelisted endpoints.
	Delegates to can_access_assessment so the endpoint and the has_permission hook
	share one reading; kept as a name since lms_quiz.py and utils.py still call it."""
	return can_access_assessment("LMS Quiz", quiz, user=user)


def assessment_has_permission(doc, ptype="read", user=None):
	"""Document half of the assessment pair, registered for all three doctypes.

	The doctype is read off the document rather than taken per registration: a quiz,
	an assignment and a programming exercise are one sentence here, and three wrappers
	would be three places for it to drift.

	A brand-new document returns no opinion: its scope lives entirely in rows that
	name it — LMS Lesson Assessment placements and a batch's LMS Assessment rows —
	and a document with no name yet has nothing for them to point at, so the
	DocPerm grant governs. `ptype == "create"` alone is not that signal: inserting
	a child row (a question, a test case, an `authors` entry) onto an *existing*
	assessment reaches this same hook with ptype="create" and the existing parent
	attached, and must be checked as authoring that parent, not waved through.
	"""
	if doc.doctype not in ASSESSMENT_DOCTYPES:
		return True
	if doc.is_new():
		return True

	user = user or frappe.session.user
	if ptype in ASSESSMENT_READ_PTYPES:
		# Staff read as staff, never as an enrolled learner; learners reach here
		# only through learner_access.can_read.
		if Member(user).is_staff:
			return can_read_as_staff(doc.doctype, doc.name, user=user)
		return can_access_assessment(doc.doctype, doc.name, user=user)
	# Frappe ORs a write share in for `write` but not for `create`, which a child
	# row insert asks of its parent.
	if ptype == "create" and frappe.share.get_shared(
		doc.doctype, user, rights=["write"], filters=[["share_name", "=", doc.name]], limit=1
	):
		return True
	return can_author_assessment(doc.doctype, doc.name, user=user)


def _assessment_answer(
	doctype: str,
	name: str,
	user: str | None,
	*,
	include_members: bool,
	include_evaluators: bool | None = None,
) -> bool:
	"""Site admin, moderator or content author, then a course that places it, then
	a batch that runs it."""
	if doctype not in ASSESSMENT_DOCTYPES or not isinstance(name, str) or not name:
		return False
	if not frappe.db.exists(doctype, name):
		return False

	original_user = frappe.session.user
	user = user or original_user
	try:
		# The can_modify_* / get_membership helpers read session.user.
		frappe.session.user = user
		if (
			Member(user).is_moderator
			or is_content_author(doctype, name, user)
			or is_open_to_staff(doctype, name, user)
		):
			return True
		return _reaches_through_a_course(
			doctype,
			name,
			user,
			include_members=include_members,
			include_evaluators=include_members if include_evaluators is None else include_evaluators,
		) or _reaches_through_a_batch(doctype, name, user, include_members=include_members)
	finally:
		frappe.session.user = original_user


def _reaches_through_a_course(
	doctype: str, name: str, user: str, *, include_members: bool, include_evaluators: bool
) -> bool:
	"""Whether any course this assessment is placed in grants `user`: one query for
	every candidate course's Course Instructor row, not one per course."""
	placements = course_placements(doctype, name)
	courses = set(placements) | _author_only_courses(doctype, name)
	if not courses:
		return False

	instructor = frappe.qb.DocType("Course Instructor")
	if taught_by("LMS Course", user).where(instructor.parent.isin(courses)).run(pluck=True):
		return True
	if include_evaluators and placements and _evaluates_a_course(user, set(placements)):
		return True
	if not include_members:
		return False

	enrolled = enrolled_in(set(placements), user)
	return any(
		_member_reaches_a_placement(course, lessons)
		for course, lessons in placements.items()
		if course in enrolled
	)


def _evaluates_a_course(user: str, courses: set) -> bool:
	"""Whether `user` grades one of `courses` in a batch, or as the course's Grader,
	who grades its students' submissions."""
	batch_course = frappe.qb.DocType("Batch Course")
	if _evaluated_courses(user).where(batch_course.course.isin(courses)).run():
		return True
	return bool(_graded_courses(user, courses))


def enrolled_in(courses: set, user: str) -> set:
	"""Which of `courses` `user` is enrolled in -- one query for every candidate
	course, not one per course."""
	if not courses:
		return set()
	return set(
		frappe.get_all(
			"LMS Enrollment",
			filters={"member": user, "course": ("in", list(courses))},
			pluck="course",
		)
	)


def _evaluated_courses(user: str):
	"""Courses of an existing batch `user` is a Grader of, as a subquery."""
	batch_course = frappe.qb.DocType("Batch Course")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(batch_course)
		.join(batch)
		.on(batch.name == batch_course.parent)
		.select(batch_course.course)
		.where(
			batch_course.parent.isin(role_parents("LMS Batch", GRADER, user))
			& (batch_course.parenttype == "LMS Batch")
		)
	)


def _member_reaches_a_placement(course: str, lessons: set) -> bool:
	"""An already-enrolled member reaches it through a lesson the sequential gate
	leaves open."""
	locked = get_locked_lessons(course)
	# A placement with no owning lesson cannot be checked against the lock set at all:
	# `None not in locked` is true of every course, which would grant a still-locked
	# assessment to any enrolled member.
	return not locked or any(lesson and lesson not in locked for lesson in lessons)


def _reaches_through_a_batch(doctype: str, name: str, user: str, *, include_members: bool) -> bool:
	"""Whether any batch running this assessment grants `user`: instructor, Grader,
	or (when include_members) an enrolled student."""
	batches = running_batches(doctype, name)
	if not batches:
		return False

	instructor = frappe.qb.DocType("Course Instructor")
	if taught_by("LMS Batch", user).where(instructor.parent.isin(batches)).run(pluck=True):
		return True
	if set(batches) & set(role_parents("LMS Batch", GRADER, user).run(pluck=True)):
		return True
	if not include_members:
		return False
	return bool(
		frappe.get_all("LMS Batch Enrollment", filters={"batch": ("in", batches), "member": user}, limit=1)
	)


def running_batches(doctype: str, name: str) -> list:
	"""Batches whose assessment list references this assessment, joined against
	LMS Batch so a deleted batch's stray row is dropped."""
	assessment = frappe.qb.DocType("LMS Assessment")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(assessment)
		.join(batch)
		.on(batch.name == assessment.parent)
		.select(assessment.parent)
		.where((assessment.assessment_type == doctype) & (assessment.assessment_name == name))
	).run(pluck=True)


def _resolve_lesson_courses(lessons: list) -> dict:
	"""``{lesson: course}`` for every lesson in `lessons`, resolved through its
	chapter like :func:`resolve_lesson_course` -- one query for the whole set."""
	if not lessons:
		return {}
	lesson = frappe.qb.DocType("Course Lesson")
	chapter = frappe.qb.DocType("Course Chapter")
	rows = (
		frappe.qb.from_(lesson)
		.join(chapter)
		.on(chapter.name == lesson.chapter)
		.select(lesson.name, chapter.course)
		.where(lesson.name.isin(lessons))
	).run(as_dict=True)
	return {row.name: row.course for row in rows if row.course}


def course_placements(doctype: str, name: str) -> dict:
	"""``{course: {lesson, ...}}`` for every course a student-visible lesson places
	it in, plus (for a quiz) the lessons naming it by the hand-set `quiz_id`."""
	lessons = _placement_lessons(doctype, name, instructor_only=0)
	if doctype == "LMS Quiz":
		lessons = lessons + frappe.get_all("Course Lesson", filters={"quiz_id": name}, pluck="name")

	placements = {}
	for lesson, course in _resolve_lesson_courses(lessons).items():
		placements.setdefault(course, set()).add(lesson)
	return placements


def _author_only_courses(doctype: str, name: str) -> set:
	"""Courses that reach this assessment only through authorship: an
	instructor_only placement, or the pre-placement-table course stamp."""
	lessons = _placement_lessons(doctype, name, instructor_only=1)
	courses = set(_resolve_lesson_courses(lessons).values())
	_add_legacy_stamp_course(doctype, name, courses)
	return courses


def _placement_lessons(doctype: str, name: str, *, instructor_only: int) -> list:
	"""The lessons placing this assessment, from the table a lesson save rebuilds."""
	return frappe.get_all(
		"LMS Lesson Assessment",
		filters={
			"assessment_type": doctype,
			"assessment_name": name,
			"parenttype": "Course Lesson",
			"instructor_only": instructor_only,
		},
		pluck="parent",
	)


def _add_legacy_stamp_course(doctype: str, name: str, courses: set):
	"""Fold in the pre-placement-table course stamp, which only ever grants an
	author. The stamp's own lesson wins over the stamped course whenever it
	resolves; the stamped course is the fallback."""
	if doctype not in LEGACY_STAMP_DOCTYPES:
		return
	# LMS Assignment has a course and no lesson: its course is author-picked, so
	# there was never a lesson stamp to resolve through.
	fields = ["course", "lesson"] if doctype == "LMS Quiz" else ["course"]
	stamp = frappe.db.get_value(doctype, name, fields, as_dict=True)
	resolved = resolve_lesson_course(stamp.lesson) if stamp.get("lesson") else None
	course = resolved or stamp.course
	if course:
		courses.add(course)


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


def administrable_assessments(doctype: str, user: str | None = None, *, include_evaluators: bool = False):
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


def _graded_courses(user: str, courses: set) -> set:
	"""Which of `courses` `user` is a Grader of."""
	if not courses:
		return set()
	return set(courses) & set(role_parents("LMS Course", GRADER, user).run(pluck=True))


def _assessment_reach_condition(
	doctype: str, assessment, user: str, *, include_members: bool, include_evaluators: bool = False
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


def authored_condition(doctype: str, assessment, user: str):
	"""SQL mirror of :func:`is_content_author`: a stored `authors` row naming
	`user`, or -- only when the row carries no `authors` rows at all -- its owner."""
	author = frappe.qb.DocType("LMS Content Author")
	named_doctype = LiteralValue(frappe.db.escape(doctype))
	named_field = LiteralValue(frappe.db.escape("authors"))
	member = LiteralValue(frappe.db.escape(user))

	def _authors_for(*extra):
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
	doctype: str, assessment, user: str, *, include_members: bool, include_evaluators: bool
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


def _enrolled_courses(user: str):
	"""The courses `user` is enrolled in, as a subquery."""
	enrollment = frappe.qb.DocType("LMS Enrollment")
	return (
		frappe.qb.from_(enrollment)
		.select(enrollment.course)
		.where(enrollment.member == LiteralValue(frappe.db.escape(user)))
	)


def _placed_in_a_lesson(doctype: str, assessment, courses, *, student_visible_only: bool):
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


def _placed_by_quiz_id(assessment, courses):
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


def _legacy_stamp_condition(doctype: str, assessment, courses):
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


def _batch_condition(doctype: str, assessment, user: str, *, include_members: bool):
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


@frappe.whitelist(methods=["GET"])
def get_assessment_authors(doctype: str, name: str) -> dict:
	"""The authors of one assessment with their names and avatars, and whether the
	caller may change them. Staff reach only: an enrolled learner gets nothing."""
	if not isinstance(doctype, str) or doctype not in ASSESSMENT_DOCTYPES:
		frappe.throw(_("Invalid assessment type"))
	if not isinstance(name, str) or not name:
		frappe.throw(_("Invalid assessment"))
	if not can_administer_assessment(doctype, name):
		frappe.throw(_("You do not have permission to view this assessment"), frappe.PermissionError)

	authors = stored_authors(doctype, name) or [frappe.db.get_value(doctype, name, "owner")]
	return {"authors": _author_rows(authors), "can_edit": can_author_assessment(doctype, name)}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_assessment_access(doctype: str, name: str) -> AssessmentAccess:
	"""Who an assessment is shared with, by username, for anyone who may read it."""
	_check_assessment_doctype(doctype)
	frappe.has_permission(doctype, "read", doc=name, throw=True)
	return get_access(doctype, name)


@frappe.whitelist(methods=["POST"])
def set_assessment_access(doctype: str, name: str, general_access: str, people: list) -> AssessmentAccess:
	"""Set an assessment's general access and replace its shares; for its authors,
	editors and Moderators. `people` holds `{username, access: "read" | "write"}`."""
	_check_assessment_doctype(doctype)
	return set_access(doctype, name, general_access, people)


def _check_assessment_doctype(doctype: str) -> None:
	if doctype not in ASSESSMENT_DOCTYPES:
		frappe.throw(_("Invalid assessment type"))


# email-ids: authors may be named by user ID again once no user ID is an email.
def _author_rows(authors: list[str]) -> list[dict]:
	"""By username, never user ID. Read through get_all so a reviewer needs no User read."""
	fields = ["name", "username", "full_name", "user_image"]
	users = {user.pop("name"): user for user in frappe.get_all("User", {"name": ("in", authors)}, fields)}
	return [users[author] for author in authors if author in users]
