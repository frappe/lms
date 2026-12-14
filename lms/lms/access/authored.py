# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Write gate for the authored content library: LMS Quiz, LMS Assignment, LMS Programming
Exercise, LMS Question and LMS Program."""

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.model.document import Document
from pypika.queries import QueryBuilder
from pypika.terms import LiteralValue

from lms.lms.access.request_memo import memoize_for_request
from lms.lms.people import can_own, is_eligible
from lms.lms.roles import Member

if TYPE_CHECKING:
	from lms.lms.doctype.batch_course.batch_course import BatchCourse
	from lms.lms.doctype.course_chapter.course_chapter import CourseChapter
	from lms.lms.doctype.course_instructor.course_instructor import CourseInstructor
	from lms.lms.doctype.lms_assessment.lms_assessment import LMSAssessment
	from lms.lms.doctype.lms_assignment.lms_assignment import LMSAssignment
	from lms.lms.doctype.lms_batch.lms_batch import LMSBatch
	from lms.lms.doctype.lms_course.lms_course import LMSCourse
	from lms.lms.doctype.lms_price.lms_price import LMSPrice
	from lms.lms.doctype.lms_program.lms_program import LMSProgram
	from lms.lms.doctype.lms_program_member.lms_program_member import LMSProgramMember
	from lms.lms.doctype.lms_programming_exercise.lms_programming_exercise import LMSProgrammingExercise
	from lms.lms.doctype.lms_question.lms_question import LMSQuestion
	from lms.lms.doctype.lms_quiz.lms_quiz import LMSQuiz
	from lms.lms.doctype.lms_quiz_question.lms_quiz_question import LMSQuizQuestion


# LMS Quiz, LMS Programming Exercise, LMS Assignment and LMS Question are one
# shared library that no single course owns, so write narrows to the people named
# in `authors` instead of to a course. Read stays wide: one library, both
# authoring roles, and the student half of the read is a separate rule.

SITE_ADMIN_ROLE = "System Manager"

# `share`, `export` and `report` are deliberately absent: this field records who
# may change the content, not who may pass it on. `create` is here because a child
# row's insert is checked against its PARENT -- has_child_permission ends at
# has_permission(parent, "create", doc=<the parent>) -- so without it any holder of
# the role appends a question, or themselves, to another author's row. `None` is
# absent because get_doc_permissions passes it for "no ptype asked", and refusing
# that returns an empty permission map for a user who genuinely holds read.
NARROWED_PTYPES = ("write", "delete", "create")


def is_site_administrator(user: str | None = None) -> bool:
	"""Whether `user` administers this site rather than authoring one row on it.

	A has_permission hook can only subtract, so a role holding a DocPerm row and
	absent from the predicate is denied silently. This app has locked its site
	administrators out once already -- patches/v2_0/restore_system_manager_perms.py.
	"""
	user = user or frappe.session.user
	return user == "Administrator" or SITE_ADMIN_ROLE in frappe.get_roles(user)


def owns(doctype: str, name: str | None, *, user: str | None = None) -> bool:
	"""Its owner, a Moderator or a site administrator: who deletes a course or batch
	and hands it to someone else."""
	user = user or frappe.session.user
	return Member(user).is_moderator or is_record_owner(doctype, name, user=user)


def is_record_owner(doctype: str, name: str | None, *, user: str | None = None) -> bool:
	"""The document's owner, while they keep the site role owning needs."""
	user = user or frappe.session.user
	return (
		isinstance(name, str)
		and bool(name)
		and frappe.get_cached_value(doctype, name, "owner") == user
		and can_own(doctype, user)
	)


def role_parents(doctype: str, role: str, user: str) -> QueryBuilder:
	"""Courses or batches whose People give `user` the `role`, as a subquery. Empty once
	`user` loses the site role the People role needs, as for a demoted Grader."""
	assignment = frappe.qb.DocType("LMS Role Assignment")
	query = (
		frappe.qb.from_(assignment)
		.select(assignment.parent)
		.where(
			(assignment.member == LiteralValue(frappe.db.escape(user)))
			& (assignment.parenttype == doctype)
			& (assignment.parentfield == "people")
			& (assignment.role == role)
		)
	)
	return query if is_eligible(user, role, doctype) else query.where(LiteralValue("1 = 0"))


def stored_authors(doctype: str, name: str) -> list[str]:
	"""The `authors` rows as the database holds them, not as a save proposes them.

	Gating on the submitted list would let anyone who can reach the form write
	themselves into the list that decides whether they may write. A row whose
	`author` is empty is dropped: it is still truthy, so it would skip the `owner`
	fallback and lock the creator out of their own row.
	"""
	rows = frappe.get_all(
		"LMS Content Author",
		filters={"parent": name, "parenttype": doctype, "parentfield": "authors"},
		pluck="author",
		order_by="idx asc",
	)
	return [author for author in rows if author]


@memoize_for_request
def is_content_author(doctype: str, name: str, user: str | None = None) -> bool:
	"""Whether `user` is one of the people responsible for this row.

	The fallback to `owner` is what makes shipping no backfill patch safe: every row
	written before the field existed carries an empty `authors`. It is a fallback
	and not an addition -- once somebody is named, the row has been handed over.
	"""
	user = user or frappe.session.user
	authors = stored_authors(doctype, name)
	if authors:
		return user in authors
	return frappe.db.get_value(doctype, name, "owner") == user


def has_authored_content_permission(doc: Document, ptype: str | None = None, user: str | None = None) -> bool:
	"""has_permission for every doctype carrying `authors`, registered in hooks.py.

	A document with no name is a row being created, which is not scoped: insert
	calls check_permission("create") before set_new_name.
	"""
	if ptype not in NARROWED_PTYPES:
		return True
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True
	if doc is None or doc.get("__islocal") or not doc.get("name"):
		return True
	return is_content_author(doc.doctype, doc.name, user)


def refuse_moving_child_rows_out_of_content_the_user_cannot_write(
	doc: Document, method: str | None = None
) -> None:
	"""doc_events `validate` for documents whose child rows must not be taken from elsewhere.

	A child never fires doc_events when its parent saves it, while
	Document.update_child_table db_updates every submitted row by name with no
	ownership check, so the parent has to ask on the row's behalf.
	"""
	for field in doc.meta.get_table_fields():
		submitted = [row.name for row in doc.get(field.fieldname) or [] if not row.is_new()]
		refuse_rows_taken_from_a_parent_the_user_cannot_write(field.options, submitted, doc.name, doc.doctype)
	refuse_author_change_by_a_non_author(doc)


def refuse_row_saved_without_its_parent(doc: "BatchCourse | Document", method: str | None = None) -> None:
	"""doc_events `validate` and `on_trash` for child rows whose parent's `validate` holds
	their rules: prices, who authors a course, what a batch contains. Frappe lets anyone who
	may write the parent save or delete one row alone, and that skips those rules."""
	if doc.flags.ignore_permissions or Member().is_moderator:
		return
	frappe.throw(
		_("Change this through its {0}.").format(_(doc.parenttype or "parent")), frappe.PermissionError
	)


def refuse_author_change_by_a_non_author(doc: Document) -> None:
	"""Authors may delete; someone the content is shared with to edit may not make
	themselves one."""
	if doc.is_new() or not doc.meta.has_field("authors"):
		return
	stored = stored_authors(doc.doctype, doc.name)
	if sorted(stored) == sorted(row.author for row in doc.authors):
		return
	user = frappe.session.user
	if (
		is_content_author(doc.doctype, doc.name, user)
		or is_site_administrator(user)
		or Member(user).is_moderator
	):
		return
	frappe.throw(_("Only an author can change who the authors are."), frappe.PermissionError)


def refuse_rows_taken_from_a_parent_the_user_cannot_write(
	child_doctype: str, row_names: list[str], parent: str, parenttype: str
) -> None:
	"""One SELECT per child table, and one permission check per parent being left."""
	named = [name for name in row_names if name]
	if not named:
		return
	stored_rows = frappe.get_all(
		child_doctype, filters={"name": ("in", named)}, fields=["parent", "parenttype"]
	)
	checked = {}
	for stored in stored_rows:
		source = (stored.parenttype, stored.parent)
		if source == (parenttype, parent):
			continue
		if source not in checked:
			checked[source] = can_write_the_stored_parent(*source)
		if checked[source]:
			continue
		frappe.throw(
			_("You do not have permission to move this row out of {0} {1}").format(
				_(stored.parenttype), stored.parent
			),
			frappe.PermissionError,
		)


def can_write_the_stored_parent(parenttype: str, parent: str) -> bool:
	"""A stored parent that no longer exists is not one anybody may write through.

	has_permission resolves a docname with get_lazy_doc, which throws
	DoesNotExistError for a deleted parent -- so without this the caller gets a 404
	naming somebody else's docname instead of the refusal.
	"""
	if not (parenttype and parent):
		return False
	if not frappe.db.exists(parenttype, parent):
		return False
	return frappe.has_permission(parenttype, "write", doc=parent)
