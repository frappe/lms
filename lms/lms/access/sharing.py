# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Sharing an assessment the way Drive does: a general access level plus Frappe's
DocShare per person. Only staff may hold a share of authored content, since a share
grants past every permission hook."""

from typing import Literal, TypedDict

import frappe
import frappe.share
from frappe import _
from frappe.model.document import Document
from pypika.queries import QueryBuilder
from pypika.terms import LiteralValue

from lms.lms.access.assessment_placements import ASSESSMENT_DOCTYPES
from lms.lms.access.request_memo import memoize_for_request
from lms.lms.roles import STAFF_ROLES, Member

RESTRICTED = "Restricted"
ALL_STAFF = "All staff"
GENERAL_ACCESS = (RESTRICTED, ALL_STAFF)

Access = Literal["read", "write"]


class SharedPerson(TypedDict):
	username: str
	full_name: str
	user_image: str | None
	access: Access


class AssessmentAccess(TypedDict):
	general_access: str
	people: list[SharedPerson]
	can_share: bool


class SharedWithStaffOnly:
	"""For authored content: assessments, questions and programs. DocShare.validate calls
	`validate_share` on the shared document."""

	def validate_share(self, docshare: Document) -> None:
		if not (docshare.read or docshare.write or docshare.share):
			# An unshare saves the row with every right cleared before deleting it.
			return
		if docshare.everyone:
			frappe.throw(_("This cannot be shared with everyone."), frappe.PermissionError)
		if not Member(docshare.user).is_staff:
			frappe.throw(_("This can only be shared with staff."), frappe.PermissionError)


# People decides who reads and edits these. A share would outlive the person's place in it.
SHARED_THROUGH_PEOPLE = (
	"LMS Course",
	"Course Chapter",
	"Course Lesson",
	"LMS Batch",
	"LMS Live Class",
	"LMS Live Class Participant",
	"LMS Enrollment",
	"LMS Batch Enrollment",
	"LMS Batch Feedback",
	"LMS Course Progress",
	"LMS Course Review",
	"LMS Video Watch Duration",
	"LMS Certificate",
	"LMS Certificate Request",
	"LMS Certificate Evaluation",
	"LMS Quiz Submission",
	"LMS Quiz Violation Log",
	"LMS Assignment Submission",
	"LMS Programming Exercise Submission",
)


def refuse_share_past_people(docshare: Document, method: str | None = None) -> None:
	"""DocShare validate. An unshare clears every right before it deletes the row, so it passes."""
	if docshare.share_doctype in SHARED_THROUGH_PEOPLE and (
		docshare.read or docshare.write or docshare.share
	):
		frappe.throw(
			_("Course and batch records are not shared one by one. Add the person in People instead."),
			frappe.PermissionError,
		)


def unshare_from_former_staff(user: Document, method: str | None = None) -> None:
	"""User on_update: a share grants read past every hook, so it goes with the staff role."""
	if {row.role for row in user.roles} & set(STAFF_ROLES):
		return
	staff_shared = (*ASSESSMENT_DOCTYPES, "LMS Question", "LMS Program")
	share = frappe.qb.DocType("DocShare")
	(
		frappe.qb.from_(share)
		.delete()
		.where(share.share_doctype.isin(staff_shared) & (share.user == user.name))
	).run()


def shared_names(doctype: str, user: str, right: Access = "read") -> QueryBuilder:
	"""Names of `doctype` shared with `user` for `right`, as a subquery."""
	share = frappe.qb.DocType("DocShare")
	return (
		frappe.qb.from_(share)
		.select(share.share_name)
		.where(
			(share.share_doctype == LiteralValue(frappe.db.escape(doctype)))
			& (share.user == LiteralValue(frappe.db.escape(user)))
			& (share[right] == 1)
		)
	)


@memoize_for_request
def is_open_to_staff(doctype: str, name: str, user: str) -> bool:
	"""Whether `user` is staff and the assessment is "All staff" or shared with them for read."""
	if not Member(user).is_staff:
		return False
	if frappe.db.get_value(doctype, name, "general_access") == ALL_STAFF:
		return True
	return bool(
		frappe.db.exists("DocShare", {"share_doctype": doctype, "share_name": name, "user": user, "read": 1})
	)


def get_access(doctype: str, name: str) -> AssessmentAccess:
	"""General access and the people it is shared with, by username."""
	shares = frappe.get_all(
		"DocShare",
		filters={"share_doctype": doctype, "share_name": name, "everyone": 0},
		fields=["user", "write"],
	)
	users = {
		user.name: user
		for user in frappe.get_all(
			"User",
			filters={"name": ("in", [share.user for share in shares])},
			fields=["name", "username", "full_name", "user_image"],
		)
	}
	people = [
		SharedPerson(
			username=users[share.user].username,
			full_name=users[share.user].full_name or users[share.user].username,
			user_image=users[share.user].user_image,
			access="write" if share.write else "read",
		)
		for share in shares
		if share.user in users
	]
	return AssessmentAccess(
		general_access=frappe.db.get_value(doctype, name, "general_access") or RESTRICTED,
		people=sorted(people, key=lambda person: person["full_name"]),
		can_share=bool(frappe.has_permission(doctype, "share", doc=name)),
	)


def set_access(doctype: str, name: str, general_access: str, people: list[dict]) -> AssessmentAccess:
	"""Set general access and replace the shares. `people` holds `{username, access}`."""
	frappe.has_permission(doctype, "share", doc=name, throw=True)
	if general_access not in GENERAL_ACCESS:
		frappe.throw(_("General access must be one of {0}").format(", ".join(GENERAL_ACCESS)))

	wanted = _shares_by_user(people)
	doc = frappe.get_doc(doctype, name)
	if doc.get("general_access") != general_access:
		doc.general_access = general_access
		doc.save()

	current = frappe.get_all(
		"DocShare",
		filters={"share_doctype": doctype, "share_name": name, "everyone": 0},
		fields=["user", "write"],
	)
	for share in current:
		if share.user not in wanted:
			frappe.share.set_permission(doctype, name, share.user, "read", 0)
		elif ("write" if share.write else "read") == wanted[share.user]:
			del wanted[share.user]
	for user, access in wanted.items():
		can_edit = int(access == "write")
		frappe.share.add_docshare(doctype, name, user, write=can_edit, share=can_edit)
	return get_access(doctype, name)


def _shares_by_user(people: list[dict]) -> dict[str, Access]:
	"""`{user ID: access}` for `people`, refusing an unknown username or access level."""
	if not isinstance(people, list):
		frappe.throw(_("People must be a list."))
	access_by_username = {}
	for person in people:
		access = person.get("access") if isinstance(person, dict) else None
		if access not in ("read", "write") or not isinstance(person.get("username"), str):
			frappe.throw(_("Each person needs a username and an access of read or write."))
		access_by_username[person["username"]] = access

	users = frappe.get_all(
		"User",
		filters={"username": ("in", list(access_by_username)), "enabled": 1},
		fields=["name", "username"],
	)
	unknown = set(access_by_username) - {user.username for user in users}
	if unknown:
		frappe.throw(_("No such user: {0}").format(", ".join(sorted(unknown))))
	return {user.name: access_by_username[user.username] for user in users}
