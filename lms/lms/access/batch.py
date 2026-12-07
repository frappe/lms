# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Batch staff rules: owners, People (Editors, Graders, Live class conductors) and the
conferencing accounts they may use."""

import frappe
from pypika.terms import LiteralValue

from lms.lms.access.authored import is_site_administrator, owns, role_parents
from lms.lms.people import EDITOR, GRADER, LIVE_CLASS_CONDUCTOR, has_role, is_grader
from lms.lms.roles import Member


def can_author_batch(batch: str | None, *, user: str | None = None) -> bool:
	"""Batch staff: its owner or anyone in its People. Reaches staff views, not edits."""
	return (
		owns("LMS Batch", batch, user=user)
		or certifies_batch(batch, user=user)
		or conducts_live_classes(batch, user=user)
	)


def can_instruct_batch(batch: str | None, *, user: str | None = None) -> bool:
	"""Who edits the batch: its owner or an Editor (mirrored into Course Instructor)."""
	user = user or frappe.session.user
	return owns("LMS Batch", batch, user=user) or _batch_tags(batch, "Course Instructor", "instructor", user)


def conducts_live_classes(batch: str | None, *, user: str | None = None) -> bool:
	"""A Live class conductor of the stored batch."""
	user = user or frappe.session.user
	return exists_batch(batch) and has_role("LMS Batch", batch, LIVE_CLASS_CONDUCTOR, user)


def can_run_live_classes(batch: str | None, *, user: str | None = None) -> bool:
	"""Who schedules and changes the batch's live classes: its editors and conductors."""
	return can_instruct_batch(batch, user=user) or conducts_live_classes(batch, user=user)


def certifies_batch(batch: str | None, *, user: str | None = None) -> bool:
	"""Who issues the batch's certificates: a Moderator, an Editor or a Grader. Not its
	owner as such, nor a live class conductor."""
	user = user or frappe.session.user
	if is_site_administrator(user) or Member(user).is_moderator:
		return True
	return exists_batch(batch) and (
		has_role("LMS Batch", batch, EDITOR, user) or is_grader(user, None, batch)
	)


def exists_batch(batch) -> bool:
	return isinstance(batch, str) and bool(batch) and bool(frappe.db.exists("LMS Batch", batch))


def can_read_all_live_class_attendance(user: str | None = None) -> bool:
	"""Site administrators, Moderators and Batch Evaluators read every class's attendance."""
	user = user or frappe.session.user
	roles = frappe.get_roles(user)
	return is_site_administrator(user) or "Moderator" in roles or "Batch Evaluator" in roles


def evaluator_role_reads_batch(batch: str | None, *, user: str | None = None) -> bool:
	"""The Batch Evaluator role alone reaches a published batch's staff views; an
	unpublished one needs a tag (:func:`can_author_batch`)."""
	user = user or frappe.session.user
	if "Batch Evaluator" not in frappe.get_roles(user):
		return False
	return bool(frappe.db.get_value("LMS Batch", batch, "published"))


def _batch_tags(batch: str | None, child_doctype: str, field: str, user: str) -> bool:
	# A deleted batch leaves its Course Instructor rows behind.
	if not exists_batch(batch):
		return False
	return bool(frappe.db.exists(child_doctype, {"parent": batch, "parenttype": "LMS Batch", field: user}))


def authored_batch_condition(field, user: str):
	"""qb condition: `field` names a batch `user` owns or is in the People of.
	IN subqueries rather than a UNION, which MariaDB rejects inside IN."""
	batch = frappe.qb.DocType("LMS Batch")
	owned = (
		frappe.qb.from_(batch).select(batch.name).where(batch.owner == LiteralValue(frappe.db.escape(user)))
	)
	return (
		field.isin(taught_by("LMS Batch", user))
		| field.isin(role_parents("LMS Batch", GRADER, user))
		| field.isin(role_parents("LMS Batch", LIVE_CLASS_CONDUCTOR, user))
		| field.isin(owned)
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
	are an instructor of. False for a missing account too, so callers can refuse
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


def taught_by(doctype: str, user: str):
	"""Names of existing `doctype` rows `user` instructs. Joining the parent drops
	Course Instructor rows a deleted course/batch left behind."""
	instructor = frappe.qb.DocType("Course Instructor")
	parent = frappe.qb.DocType(doctype)
	return (
		frappe.qb.from_(instructor)
		.join(parent)
		.on(parent.name == instructor.parent)
		.select(instructor.parent)
		.where(
			(instructor.instructor == LiteralValue(frappe.db.escape(user)))
			& (instructor.parenttype == doctype)
		)
	)
