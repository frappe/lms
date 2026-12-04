"""Take back from learners what Frappe's Desk User role gives every System User.

Learners are System Users, so they hold Desk User and its DocPerms on core doctypes
(Event, Note, User, Dashboard...). Those suit staff; here anyone who signs up gets them.
Only accounts whose sole role is LMS Student lose anything.
"""

import frappe
from frappe.model.document import Document

from lms.lms.roles import Member

# Event: Desk User may write any Public event, and create events in other users' calendars.
READ_ONLY_FOR_LEARNERS = frozenset({"Event"})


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
