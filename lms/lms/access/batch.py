# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Batch staff rules: owners, People (Editors, Graders, Live class conductors) and the
conferencing accounts they may use."""

import frappe
from pypika.queries import QueryBuilder
from pypika.terms import Criterion, Field, LiteralValue

from lms.lms.access.authored import owns, role_parents
from lms.lms.access.request_memo import memoize_for_request
from lms.lms.people import (
	EDITOR,
	GRADER,
	LIVE_CLASS_CONDUCTOR,
	can_own,
	has_role,
	is_eligible,
	is_grader,
)
from lms.lms.roles import Member


def is_batch_staff(batch: str | None, *, user: str | None = None) -> bool:
	"""Batch staff: its owner or anyone in its People. Reaches staff views, not edits."""
	return (
		owns("LMS Batch", batch, user=user)
		or certifies_batch(batch, user=user)
		or conducts_live_classes(batch, user=user)
	)


def can_edit_batch(batch: str | None, *, user: str | None = None) -> bool:
	"""Who edits the batch: its owner or an Editor (mirrored into Course Instructor)."""
	user = user or frappe.session.user
	return owns("LMS Batch", batch, user=user) or (
		is_eligible(user, EDITOR, "LMS Batch") and _is_batch_instructor(batch, user)
	)


def can_change_batch_assessments(batch: str | None, *, user: str | None = None) -> bool:
	"""Who adds assessments to or removes them from the batch: a Moderator, an Editor, or a
	Grader. Only that table, never the rest of the batch."""
	user = user or frappe.session.user
	return (
		Member(user).is_moderator
		or can_edit_batch(batch, user=user)
		or (exists_batch(batch) and is_grader(user, None, batch))
	)


def conducts_live_classes(batch: str | None, *, user: str | None = None) -> bool:
	"""A Live class conductor of the stored batch."""
	user = user or frappe.session.user
	return exists_batch(batch) and has_role("LMS Batch", batch, LIVE_CLASS_CONDUCTOR, user)


def can_run_live_classes(batch: str | None, *, user: str | None = None) -> bool:
	"""Who schedules and changes the batch's live classes: its editors and conductors."""
	return can_edit_batch(batch, user=user) or conducts_live_classes(batch, user=user)


def certifies_batch(batch: str | None, *, user: str | None = None) -> bool:
	"""Who issues the batch's certificates: a Moderator, an Editor or a Grader. Not its
	owner as such, nor a live class conductor."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True
	return exists_batch(batch) and (
		has_role("LMS Batch", batch, EDITOR, user) or is_grader(user, None, batch)
	)


def exists_batch(batch: str | None) -> bool:
	return (
		isinstance(batch, str)
		and bool(batch)
		and frappe.get_cached_value("LMS Batch", batch, "name") is not None
	)


@memoize_for_request
def _is_batch_instructor(batch: str | None, user: str) -> bool:
	# A deleted batch leaves its Course Instructor rows behind.
	if not exists_batch(batch):
		return False
	return bool(
		frappe.db.exists(
			"Course Instructor", {"parent": batch, "parenttype": "LMS Batch", "instructor": user}
		)
	)


def authored_batch_condition(field: Field, user: str) -> Criterion:
	"""qb condition: `field` names a batch `user` owns or is in the People of.
	IN subqueries rather than a UNION, which MariaDB rejects inside IN."""
	return (
		field.isin(taught_by("LMS Batch", user))
		| field.isin(role_parents("LMS Batch", GRADER, user))
		| field.isin(role_parents("LMS Batch", LIVE_CLASS_CONDUCTOR, user))
	)


# The LMS Batch / LMS Live Class field that names each kind of conferencing account.
CONFERENCING_ACCOUNT_FIELDS = {
	"LMS Zoom Settings": "zoom_account",
	"LMS Google Meet Settings": "google_meet_account",
}


def can_use_conferencing_account(
	doctype: str, account: str | None, batch: str | None = None, *, user: str | None = None
) -> bool:
	"""An account the user can read, their own, or the one stored on a batch they
	may run live classes for. False for a missing account too, so callers can refuse
	both with one message and not reveal which accounts exist."""
	user = user or frappe.session.user
	if not isinstance(account, str) or not account or not frappe.db.exists(doctype, account):
		return False
	if frappe.has_permission(doctype, "read", account, user=user):
		return True
	if frappe.db.get_value(doctype, account, "member") == user:
		return True
	if not isinstance(batch, str) or not batch:
		return False

	field = CONFERENCING_ACCOUNT_FIELDS[doctype]
	return frappe.db.get_value("LMS Batch", batch, field) == account and can_run_live_classes(
		batch, user=user
	)


def taught_by(doctype: str, user: str) -> QueryBuilder:
	"""Names of the courses or batches (`doctype`) `user` is an Editor of or owns, while they keep
	the site role each needs: the SQL counterpart of can_edit_course. A subquery over `doctype`'s table, to narrow by `name`."""
	instructor = frappe.qb.DocType("Course Instructor")
	parent = frappe.qb.DocType(doctype)
	member = LiteralValue(frappe.db.escape(user))
	edited = (
		frappe.qb.from_(instructor)
		.select(instructor.parent)
		.where((instructor.instructor == member) & (instructor.parenttype == doctype))
	)
	if not is_eligible(user, EDITOR, doctype):
		edited = edited.where(LiteralValue("1 = 0"))
	condition = parent.name.isin(edited)
	if can_own(doctype, user):
		condition |= parent.owner == member
	return frappe.qb.from_(parent).select(parent.name).where(condition)
