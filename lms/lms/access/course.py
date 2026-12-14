# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Course access rules shared by LMS Course, Course Chapter and the per-learner course records."""

from collections.abc import Iterable
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.permissions import get_role_permissions
from frappe.query_builder import Bracket
from pypika.queries import Table
from pypika.terms import Criterion, LiteralValue, Term, Tuple

from lms.lms.access.authored import owns
from lms.lms.access.batch import authored_batch_condition, can_author_batch, certifies_batch, taught_by
from lms.lms.access.request_memo import memoize_for_request
from lms.lms.people import can_own, is_grader
from lms.lms.roles import Member, moderators_among
from lms.lms.utils import get_membership, guest_access_allowed

if TYPE_CHECKING:
	from lms.job.doctype.lms_job_application.lms_job_application import LMSJobApplication
	from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import LMSBatchFeedback
	from lms.lms.doctype.lms_course_progress.lms_course_progress import LMSCourseProgress
	from lms.lms.doctype.lms_enrollment.lms_enrollment import LMSEnrollment


# The ptypes the LMS Course read rule answers. Every other ptype is authoring: write,
# delete and create, and also share, report, export and email, each of which either
# moves authority or hands out a whole row.
COURSE_READ_PTYPES = ("read", "select", "print")

# Rows that belong to one learner and to the authors of one course. The value is the
# field naming the learner. LMS Course Review has no member field; its controller keys
# enrollment and uniqueness on `owner`, so the rule does too.
COURSE_RECORD_MEMBER_FIELDS = {
	"LMS Course Progress": "member",
	"LMS Video Watch Duration": "member",
	"LMS Course Review": "owner",
	"LMS Enrollment": "member",
}


def can_author_course(course: str, *, user: str | None = None) -> bool:
	"""Who edits a course: a Moderator, its owner or an Editor (mirrored into Course Instructor)."""
	user = user or frappe.session.user
	return owns("LMS Course", course, user=user) or is_course_editor(course, user)


@memoize_for_request
def is_course_editor(course: str | None, user: str) -> bool:
	"""An Editor of the course, mirrored into Course Instructor."""
	return isinstance(course, str) and bool(
		frappe.db.exists(
			"Course Instructor", {"parent": course, "parenttype": "LMS Course", "instructor": user}
		)
	)


def certifies(doctype: str, name: str | None, *, user: str | None = None) -> bool:
	"""Who issues the course's or batch's certificates: a Moderator, an Editor or a
	Grader. Not its owner as such, nor a live class conductor."""
	user = user or frappe.session.user
	if doctype == "LMS Batch":
		return certifies_batch(name, user=user)
	return Member(user).is_moderator or is_course_editor(name, user) or is_grader(user, name)


def can_author_course_or_its_batch(course: str | None, batch: str | None, *, user: str | None = None) -> bool:
	"""Authors of `course`, or staff of `batch` when the batch offers that course
	(any of its courses when the row names none)."""
	if can_author_course(course, user=user):
		return True
	if course and not batch_offers_course(batch, course):
		return False
	return can_author_batch(batch, user=user)


def batch_offers_course(batch: str | None, course: str) -> bool:
	return bool(
		batch
		and frappe.db.exists("Batch Course", {"parent": batch, "parenttype": "LMS Batch", "course": course})
	)


def check_can_book_evaluation(course: str, batch: str | None, member: str) -> None:
	"""Throw unless `member` may book an evaluation of `course`: enrolled, and either a
	learner of `batch` that offers it, or, for the course alone, a published course with
	evaluation on and the certificate paid for when it is sold."""
	membership = get_membership(course, member)
	if not membership:
		frappe.throw(_("You are not enrolled in this course."), frappe.PermissionError)
	if batch:
		if not batch_offers_course(batch, course):
			frappe.throw(_("This batch does not offer the course."), frappe.PermissionError)
		if not frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member}):
			frappe.throw(_("You are not enrolled in this batch."), frappe.PermissionError)
		if not frappe.db.get_value("LMS Batch", batch, "evaluation"):
			frappe.throw(_("This batch has no evaluation."), frappe.PermissionError)
		return
	details = frappe.db.get_value(
		"LMS Course", course, ["published", "evaluation", "paid_certificate"], as_dict=True
	)
	if not (details.published and details.evaluation):
		frappe.throw(_("This course has no evaluation."), frappe.PermissionError)
	if details.paid_certificate and not membership.purchased_certificate:
		frappe.throw(_("Purchase the certificate before you book its evaluation."), frappe.PermissionError)


def course_or_batch_author_condition(record: Table, user: str) -> Criterion:
	"""qb counterpart of :func:`can_author_course_or_its_batch` for a doctype with
	`course` and `batch_name` fields."""
	batch_course = frappe.qb.DocType("Batch Course")
	staffed_courses = (
		frappe.qb.from_(batch_course)
		.select(batch_course.parent, batch_course.course)
		.where((batch_course.parenttype == "LMS Batch") & authored_batch_condition(batch_course.parent, user))
	)
	no_course = record.course.isnull() | (record.course == "")
	return (
		record.course.isin(taught_by("LMS Course", user))
		| (no_course & authored_batch_condition(record.batch_name, user))
		| Tuple(record.batch_name, record.course).isin(staffed_courses)
	)


def can_access_course(course: str, *, user: str | None = None) -> bool:
	"""Who may read a course: it is published, they are enrolled, or they author it.
	Guests read published courses only while the site allows guest access."""
	if not isinstance(course, str) or not course:
		return False
	if not guest_access_allowed(user):
		return False

	published = frappe.get_cached_value("LMS Course", course, "published")
	if published is None:
		# A course that is not there is not readable, rather than not decided.
		return False
	if published:
		return True
	if can_author_course(course, user=user):
		return True
	return bool(get_membership(course, user or frappe.session.user))


def course_read_condition(user: str | None = None) -> Criterion | None:
	"""SQL counterpart of :func:`can_access_course`; None when nothing is hidden from `user`."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return None

	course = frappe.qb.DocType("LMS Course")
	if not guest_access_allowed(user):
		return course.name.isnull()
	instructor = frappe.qb.DocType("Course Instructor")
	enrollment = frappe.qb.DocType("LMS Enrollment")
	member = LiteralValue(frappe.db.escape(user))
	taught = (
		frappe.qb.from_(instructor)
		.select(instructor.parent)
		.where((instructor.instructor == member) & (instructor.parenttype == "LMS Course"))
	)
	enrolled = frappe.qb.from_(enrollment).select(enrollment.course).where(enrollment.member == member)
	return Bracket(
		(course.published == 1)
		| (course.owner == member)
		| course.name.isin(taught)
		| course.name.isin(enrolled)
	)


class EscapedValues:
	"""Inlines each value through frappe.db.escape: pypika's own quoting leaves a backslash live."""

	def get_sql(self, param_value: str, **kwargs: object) -> str:
		return frappe.db.escape(param_value)


def render_condition(condition: Term) -> str:
	quote_char = "`" if frappe.db.db_type == "mariadb" else '"'
	return condition.get_sql(with_namespace=True, quote_char=quote_char, param_wrapper=EscapedValues())


def course_record_has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
	"""Single-document counterpart of :func:`course_record_query_conditions`: a
	course progress, watch duration or review row belongs to its learner and to
	the authors of its course."""
	user = user or frappe.session.user
	if course_read_condition(user) is None:
		# Administrator or Moderator: the query side does not narrow them either.
		return True

	member_field = COURSE_RECORD_MEMBER_FIELDS.get(doc.doctype)
	# `member` is set_only_once and Frappe sets `owner` once, so a save cannot relabel either.
	if member_field and doc.get(member_field) == user and ptype not in ("create", "write", "delete"):
		# The learner's own row, which LMS methods write for them: whoever may write it
		# directly could mark their own lessons done or sign off their own course.
		return True

	# A saved row is judged by its STORED course: on progress and watch rows it is
	# fetched from the lesson after this check, so the submitted one proves nothing.
	stored = None if doc.is_new() else frappe.db.get_value(doc.doctype, doc.name, "course")
	course = stored if not doc.is_new() else _course_of_new_record(doc)
	if not course and doc.is_new():
		# Let _validate_mandatory refuse it with a friendlier message.
		return True

	moved_to = doc.get("course") if stored and doc.get("course") != course else None
	if course and all(can_author_course(c, user=user) for c in (course, moved_to) if c):
		return True

	frappe.logger("lms.security").warning(
		"Course record denied: user=%s doctype=%s name=%s course=%s ptype=%s",
		user,
		doc.doctype,
		doc.name,
		course,
		ptype,
	)
	return False


def _course_of_new_record(doc: Document) -> str | None:
	if course := doc.get("course"):
		return course
	if lesson := doc.get("lesson"):
		return frappe.db.get_value("Course Lesson", lesson, "course")
	return None


def course_record_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
	"""List-read counterpart of :func:`course_record_has_permission`, as SQL."""
	member_field = COURSE_RECORD_MEMBER_FIELDS.get(doctype)
	if not member_field:
		# "" is the list engine's spelling of "no restriction", so a doctype this
		# function does not gate has to refuse explicitly rather than by accident.
		return "1 = 0"

	user = user or frappe.session.user
	if course_read_condition(user) is None:
		return ""

	record = frappe.qb.DocType(doctype)
	member = LiteralValue(frappe.db.escape(user))
	condition = Bracket(
		(getattr(record, member_field) == member) | record.course.isin(taught_by("LMS Course", user))
	)
	return render_condition(condition)


def courses_authored_by(user: str, courses: set[str]) -> set[str]:
	"""The subset of `courses` that `user` may author (a moderator authors every one).

	can_author_course judges one course; this judges a third party --
	a file's owner -- from the tables, for a whole set in one query."""
	courses = {course for course in courses or [] if course}
	if not courses or not user:
		return set()

	if Member(user).is_moderator:
		return courses

	course = frappe.qb.DocType("LMS Course")
	return set(taught_by("LMS Course", user).where(course.name.isin(list(courses))).run(pluck=True))


def courses_authored_by_each(users: Iterable[str], courses: Iterable[str]) -> dict[str, set[str]]:
	"""courses_authored_by for several users at once: a fixed number of queries, not one per user.

	serve_resource judges one owner per File row sharing a url, so calling the
	single-user helper per owner puts a query in that loop."""
	courses = {course for course in courses or [] if course}
	users = {user for user in users or [] if user}
	if not courses or not users:
		return {}

	# A moderator authors every course; so does Administrator (courses_authored_by).
	authors_everything = moderators_among(users)
	authored = {user: set(courses) for user in authors_everything}

	rest = users - authors_everything
	if not rest:
		return authored

	for row in frappe.db.get_all(
		"Course Instructor",
		filters={
			"instructor": ("in", list(rest)),
			"parent": ("in", list(courses)),
			"parenttype": "LMS Course",
		},
		fields=["instructor", "parent"],
	):
		authored.setdefault(row.instructor, set()).add(row.parent)

	owned = {"owner": ("in", list(rest)), "name": ("in", list(courses))}
	for row in frappe.get_all("LMS Course", filters=owned, fields=["name", "owner"]):
		if can_own("LMS Course", row.owner):
			authored.setdefault(row.owner, set()).add(row.name)

	return authored


def refuse_foreign_outline_rows(course: str, doctype: str, names: Iterable[str]) -> None:
	"""A course's outline lists only its own chapters or lessons: its authors edit, export
	and teach from everything it lists."""
	foreign = frappe.get_all(doctype, {"name": ("in", list(names)), "course": ("!=", course)}, pluck="name")
	if foreign:
		frappe.throw(
			_("{0} {1} belongs to another course.").format(_(doctype), foreign[0]), frappe.PermissionError
		)


def validate_filed_for_self(doc: Document, fieldname: str) -> None:
	"""Default `fieldname` to the session user. Naming another user needs role-level
	write on the doctype, which an owner-scoped DocPerm does not give."""
	if not doc.get(fieldname):
		doc.set(fieldname, frappe.session.user)

	if doc.get(fieldname) == frappe.session.user:
		return

	if get_role_permissions(doc.doctype).get("write"):
		return

	frappe.throw(
		_("You can only submit a {0} for yourself, not for {1}.").format(
			_(doc.doctype), frappe.bold(doc.get(fieldname))
		),
		frappe.PermissionError,
		title=_("Cannot submit for another user"),
	)
