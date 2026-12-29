"""Enrolling each person in a list."""

from collections.abc import Callable
from typing import Literal

import frappe
from frappe import _

from lms.lms.access.batch import can_edit_batch
from lms.lms.access.course import can_edit_course
from lms.lms.roles import Member

PaidKind = Literal["course", "certificate", "batch"]


ENROLL_TARGETS = {
	"LMS Course": ("LMS Enrollment", "course"),
	"LMS Batch": ("LMS Batch Enrollment", "batch"),
}


SAVEPOINT = "bulk_enroll_member"

RESERVED_USERS = ("Administrator", "Guest")


def can_enroll_others(doctype: str, docname: str) -> bool:
	"""Whether the user may enroll others in, and record their payments for, this course or batch."""
	if doctype == "LMS Course":
		return can_edit_course(docname)
	if doctype == "LMS Batch":
		return can_edit_batch(docname)
	return False


def get_paid_kind(doctype: str, docname: str, purchased_certificate: bool = False) -> PaidKind | None:
	if doctype == "LMS Course":
		paid_course, paid_certificate = frappe.db.get_value(
			"LMS Course", docname, ["paid_course", "paid_certificate"]
		) or (0, 0)
		if paid_course:
			return "course"
		if purchased_certificate and paid_certificate:
			return "certificate"
		return None
	if doctype == "LMS Batch":
		return "batch" if frappe.db.get_value("LMS Batch", docname, "paid_batch") else None
	return None


def enroll_each(
	members: list[str], enroll_one: Callable[[str], str]
) -> tuple[dict[str, list[str]], list[dict]]:
	"""Each member's outcome, or their error. Emails a non-Moderator gives all go to the
	"emails" outcome, whatever happened, so the answer does not tell which have accounts."""
	unseen = {member for member in members if is_hidden_email(member)}
	outcomes: dict[str, list[str]] = {}
	errors: list[dict] = []
	for member in members:
		messages = len(frappe.local.message_log)
		frappe.db.savepoint(SAVEPOINT)
		try:
			outcome = enroll_one(member)
		except Exception as e:
			frappe.db.rollback(save_point=SAVEPOINT)
			# The row's messages are its error below, not a message for the whole request.
			del frappe.local.message_log[messages:]
			if member in unseen:
				log_hidden_failure(e)
			else:
				errors.append(
					{
						"member": member,
						"error": str(e) or _("You do not have permission to enroll this student."),
					}
				)
			outcome = None
		else:
			frappe.db.release_savepoint(SAVEPOINT)
		if member in unseen:
			del frappe.local.message_log[messages:]
			outcome = "emails"
		if outcome:
			outcomes.setdefault(outcome, []).append(member)
	add_member_names(errors)
	return outcomes, errors


class UnknownMemberError(frappe.ValidationError):
	"""No user has this username or email."""


def log_hidden_failure(error: Exception) -> None:
	"""The caller may not learn that an email has an account, so its failure goes to the Error Log."""
	if not isinstance(error, UnknownMemberError):
		frappe.log_error(title="Could not enroll a member by email")


def add_member_names(errors: list[dict]) -> None:
	"""Name each error's member, as typed, by full name."""
	if not errors:
		return
	names = get_member_names([error["member"] for error in errors])
	for error in errors:
		error["member_name"] = names.get(error["member"].lower()) or _("Unknown")


def get_member_names(members: list[str]) -> dict[str, str]:
	"""Full names keyed by each lowercased username or email, and user ID for Moderators, in `members`."""
	fields = ["username", "email", "name"] if Member().is_moderator else ["username", "email"]
	users = frappe.get_all(
		"User", or_filters={field: ("in", members) for field in fields}, fields=[*fields, "full_name"]
	)
	return {str(user[field]).lower(): user.full_name for user in users for field in fields if user[field]}


def is_hidden_email(member: str) -> bool:
	"""An email from a non-Moderator, which is answered the same whether or not it has an account."""
	return "@" in member and not Member().is_moderator


def get_member_fields(member: str) -> tuple[str, ...]:
	"""The User fields `member` may name: an email if it holds an @, else a username.
	Moderators may also give a user ID."""
	field = "email" if "@" in member else "username"
	return (field, "name") if Member().is_moderator else (field,)


def require_user(member: str) -> frappe._dict:
	"""The enabled user `member`, a username or email, names."""
	user = None
	for field in get_member_fields(member):
		user = frappe.db.get_value(
			"User", {field: member}, ["name", "enabled", "full_name", "username"], as_dict=True
		)
		if user:
			break
	if not user or user.name in RESERVED_USERS:
		frappe.throw(_("No user found for {0}.").format(member), UnknownMemberError)
	if not user.enabled:
		frappe.throw(_("User {0} is disabled.").format(user.full_name or member), frappe.ValidationError)
	return user


def require_enroll_target(doctype: str, docname: str) -> None:
	if doctype not in ENROLL_TARGETS or not isinstance(docname, str):
		frappe.throw(_("Invalid course or batch."))
	# First, so a refusal does not tell a hidden course or batch from a missing one.
	if not can_enroll_others(doctype, docname):
		frappe.throw(_("You cannot enroll students in this {0}.").format(_(doctype)), frappe.PermissionError)
	if not frappe.db.exists(doctype, docname):
		frappe.throw(_("Invalid course or batch."))
