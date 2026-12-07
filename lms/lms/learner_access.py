"""Take back from learners what Frappe gives every System User.

Learners are System Users, so they hold Desk User and its DocPerms on core doctypes
(Event, Note, User, Dashboard...), land in Desk, can search Frappe's @mention list
and get the daily event digest. That suits staff; here anyone who signs up gets it.
Only accounts whose sole role is LMS Student lose anything.
"""

from functools import wraps
from typing import Any

import frappe
from frappe import _
from frappe.core.doctype.communication import email
from frappe.core.doctype.user.user import User
from frappe.desk import search
from frappe.model.document import Document
from frappe.permissions import AUTOMATIC_ROLES
from frappe.utils import cint

from lms.lms.roles import Member, Role
from lms.lms.user import get_mentions_by_username

# Event: Desk User may write any Public event and add events to other users' calendars.
# Google Calendar and Contacts: syncs a learner has no use for.
READ_ONLY_FOR_LEARNERS = frozenset({"Event", "Google Calendar", "Google Contacts"})


def has_permission(
	doc: Document, ptype: str | None = None, user: str | None = None, debug: bool = False
) -> bool:
	"""No mail through `email.make` from any document, and no writes to READ_ONLY_FOR_LEARNERS."""
	if not Member(user).is_learner_only:
		return True
	if ptype == "email":
		return False
	return not (doc.doctype in READ_ONLY_FOR_LEARNERS and ptype in ("create", "write", "delete"))


def get_user_query_conditions(user: str | None = None) -> str:
	"""Learners list and search only themselves, not every account on the site."""
	user = user or frappe.session.user
	if not Member(user).is_learner_only:
		return ""
	return f"`tabUser`.`name` = {frappe.db.escape(user)}"


@frappe.whitelist(methods=["GET", "POST"])
def get_names_for_mentions(search_term: str, page_length: int = 10) -> list[dict[str, Any]]:
	"""Frappe's @mention search, which lists users with their emails, only for those who may
	read User anyway; by username for other staff, and nothing for learners."""
	if Member().is_learner_only:
		return []
	if not frappe.only_has_select_perm("User"):
		return search.get_names_for_mentions(search_term, page_length)
	return get_mentions_by_username(search_term, min(cint(page_length), search.MAX_MENTIONS_PAGE_LENGTH))


@frappe.whitelist(methods=["POST"])
@wraps(email.make)
def make_communication(*args: Any, **kwargs: Any) -> dict[str, str]:
	"""Frappe's email.make, refused to learners. A share grants `email` past every
	permission hook, so a document shared with a learner would let them mail anyone."""
	if Member().is_learner_only:
		frappe.throw(_("Learners cannot send email from records."), frappe.PermissionError)
	return email.make(*args, **kwargs)


def set_learner_defaults(doc: User, method: str | None = None) -> None:
	"""User before_insert: a new learner logs in to LMS, not Desk."""
	if {row.role for row in doc.roles} - set(AUTOMATIC_ROLES) <= {Role.STUDENT}:
		doc.set("default_app", doc.get("default_app") or "lms")


def turn_off_event_digest(doc: User, method: str | None = None) -> None:
	"""User after_insert: Frappe mails every System User the day's Public events, staff ones too."""
	if doc.name and Member(doc.name).is_learner_only:
		frappe.db.set_value("Notification Settings", doc.name, "enable_email_event_reminders", 0)
