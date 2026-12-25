# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Who may read, administer and author LMS Quiz, LMS Assignment and LMS Programming Exercise,
and the endpoints that show and change their authors and shares."""

import frappe
import frappe.share
from frappe import _
from frappe.model.document import Document

from lms.lms.access.assessment_lists import administrable_assessment_names, is_unrestricted
from lms.lms.access.assessment_placements import (
	ASSESSMENT_DOCTYPES,
	_author_only_courses,
	_evaluated_courses,
	_graded_courses,
	_member_reaches_a_placement,
	course_placements,
	enrolled_in,
	running_batches,
)
from lms.lms.access.authored import is_content_author, role_parents, stored_authors
from lms.lms.access.batch import taught_by
from lms.lms.access.request_memo import memoize_for_request
from lms.lms.access.sharing import (
	AssessmentAccess,
	get_access,
	is_open_to_staff,
	set_access,
)
from lms.lms.people import GRADER
from lms.lms.roles import Member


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


def assessment_has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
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
	if not exists(doctype, name):
		return False

	user = user or frappe.session.user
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


def _reaches_through_a_course(
	doctype: str, name: str, user: str, *, include_members: bool, include_evaluators: bool
) -> bool:
	"""Whether any course this assessment is placed in grants `user`: one query for
	every candidate course's Course Instructor row, not one per course."""
	placements = course_placements(doctype, name)
	courses = set(placements) | _author_only_courses(doctype, name)
	if not courses:
		return False

	if teaches_one_of("LMS Course", tuple(sorted(courses)), user):
		return True
	if include_evaluators and placements and _evaluates_a_course(user, set(placements)):
		return True
	if not include_members:
		return False

	enrolled = enrolled_in(set(placements), user)
	return any(
		_member_reaches_a_placement(course, lessons, user)
		for course, lessons in placements.items()
		if course in enrolled
	)


def exists(doctype: str, name: str) -> bool:
	return frappe.get_cached_value(doctype, name, "name") is not None


@memoize_for_request
def teaches_one_of(doctype: str, names: tuple[str, ...], user: str) -> bool:
	"""Whether `user` is an Editor or the owner of one of these courses or batches."""
	table = frappe.qb.DocType(doctype)
	return bool(taught_by(doctype, user).where(table.name.isin(names)).run(pluck=True))


def _evaluates_a_course(user: str, courses: set) -> bool:
	"""Whether `user` grades one of `courses` in a batch, or as the course's Grader,
	who grades its students' submissions."""
	batch_course = frappe.qb.DocType("Batch Course")
	if _evaluated_courses(user).where(batch_course.course.isin(courses)).run():
		return True
	return bool(_graded_courses(user, courses))


def _reaches_through_a_batch(doctype: str, name: str, user: str, *, include_members: bool) -> bool:
	"""Whether any batch running this assessment grants `user`: instructor, Grader,
	or (when include_members) an enrolled student."""
	batches = running_batches(doctype, name)
	if not batches:
		return False

	if teaches_one_of("LMS Batch", tuple(sorted(batches)), user):
		return True
	if set(batches) & set(role_parents("LMS Batch", GRADER, user).run(pluck=True)):
		return True
	if not include_members:
		return False
	return bool(
		frappe.get_all("LMS Batch Enrollment", filters={"batch": ("in", batches), "member": user}, limit=1)
	)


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
def get_deletable_assessments(doctype: str, names: str | list[str]) -> list[str]:
	"""The assessments among `names` that the caller may delete, so a list offers only those."""
	_check_assessment_doctype(doctype)
	# A GET carries the list as a JSON string.
	try:
		names = frappe.parse_json(names)
	except ValueError:
		names = None
	if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
		frappe.throw(_("Names must be a list of assessment names."), frappe.ValidationError)
	return [name for name in names[:500] if frappe.has_permission(doctype, "delete", doc=name)]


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
