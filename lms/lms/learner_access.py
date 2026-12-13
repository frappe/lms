"""Take back from learners what Frappe gives every System User.

Learners are System Users, so they hold Desk User and its DocPerms on core doctypes
(Event, Note, User, Dashboard...), land in Desk, can search Frappe's @mention list
and get the daily event digest. That suits staff; here anyone who signs up gets it.
Only accounts whose sole role is LMS Student lose anything.

User IDs and emails
-------------------
Before Frappe v17 a user's ID is their email. v17 gives new users random IDs, but
existing users keep their email as ID (frappe/frappe wiki "User IDs in Frappe v17"),
so a v17 site still has users whose ID is their email, and any API that returns an ID
may return an email. These rules hold on v16 and v17 alike:

- Learners and guests hold no DocPerm on LMS doctypes. REST, Desk, frappe.client and
  MCP would hand them `owner` and `modified_by` on every row, which no hook can hide.
  LMS methods read for them through `can_read` / `get_readable_list` and return other
  people as username, full name and image.
- LMS screens and LMS searches name every user by username, full name and image, and
  match on those only. Email and phone are for Moderators and System Managers.
- Staff (LMS Instructor, LMS Evaluator) are invited team members and keep Desk:
  user pickers, Assign To, Share and @mentions store and return IDs, so they may see
  emails there, as staff do in other Frappe apps.
- An ID is never an address: mail goes to `get_email_address(s)`, typed addresses are
  looked up with `get_user_by_email`.

Only once no user's ID is an email (say, after a site renames its users) can these
relax; `grep -rn "email-ids:" lms` lists each place: learners may get read DocPerms
back, and these methods may reduce to Frappe's own.
"""

import inspect
import sys
from functools import wraps
from types import CodeType
from typing import Any

import frappe
from frappe import _
from frappe import email as frappe_email
from frappe.core.doctype.communication import email
from frappe.core.doctype.user.user import User
from frappe.database.query import Engine
from frappe.desk import search
from frappe.desk.form import load
from frappe.model.document import Document
from frappe.permissions import AUTOMATIC_ROLES, get_role_permissions, has_user_permission
from frappe.utils import cint
from pypika.queries import QueryBuilder
from pypika.terms import Criterion

from lms.lms.roles import LMS_ROLES, Member, Role
from lms.lms.users.search import search_mentions

# Event: Desk User may write any Public event and add events to other users' calendars.
# Google Calendar and Contacts: syncs a learner has no use for.
# Desktop Icon, Workspace Sidebar: Desk User may change or delete every user's.
READ_ONLY_FOR_LEARNERS = frozenset(
	{"Event", "Google Calendar", "Google Contacts", "Desktop Icon", "Workspace Sidebar"}
)
# Notification Log: `from_user` names another user. Learners read theirs through lms.lms.notifications.get_notifications.
# User Group: lists its members by user ID.
# Note, Email Template: the team's own; Desk User may read every one.
HIDDEN_FROM_LEARNERS = frozenset({"Notification Log", "User Group", "Note", "Email Template"})


def has_permission(
	doc: Document, ptype: str | None = None, user: str | None = None, debug: bool = False
) -> bool:
	"""No mail through `email.make` from any document, no writes to READ_ONLY_FOR_LEARNERS
	and nothing of HIDDEN_FROM_LEARNERS."""
	if not Member(user).is_learner_only:
		return True
	if ptype == "email" or doc.doctype in HIDDEN_FROM_LEARNERS:
		return False
	return not (doc.doctype in READ_ONLY_FOR_LEARNERS and ptype in ("create", "write", "delete"))


# email-ids: learners and guests may get read DocPerms back once no user ID is an email;
# these two then reduce to frappe.has_permission and frappe.get_list.
def can_read(doctype: str, doc: str | Document, user: str | None = None) -> bool:
	"""``frappe.has_permission(doctype, "read", doc)``. Learners and guests hold no read
	DocPerm on LMS doctypes, since REST hands every reader `owner` and `modified_by`, so
	for them the doctype's has_permission hooks alone answer; no hook, no read."""
	if get_role_permissions(doctype, user=user).get("read"):
		return frappe.has_permission(doctype, "read", doc=doc, user=user)
	if isinstance(doc, str):
		# Child tables load only if a hook reads them.
		doc = frappe.get_lazy_doc(doctype, doc)
	if not has_user_permission(doc, user=user):
		return False
	hooks = frappe.get_hooks("has_permission").get(doctype, [])
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-codeinjection-eval - hook paths come from installed apps' hooks.py
	return bool(hooks) and all(frappe.call(hook, doc=doc, ptype="read", user=user) for hook in hooks)


def get_readable_list(doctype: str, **kwargs: Any) -> list:
	"""``frappe.get_list``. Learners and guests, who hold no read DocPerm (see
	:func:`can_read`), get the doctype's permission_query_conditions hooks instead,
	and no permlevel filtering: ask only for fields a learner may read. No hook, no rows."""
	if get_role_permissions(doctype).get("read"):
		return frappe.get_list(doctype, **kwargs)
	hooks = frappe.get_hooks("permission_query_conditions").get(doctype, [])
	if not hooks:
		return []
	as_list = kwargs.pop("as_list", False)
	query = frappe.get_all(doctype, run=False, **kwargs)
	for condition in get_site_conditions(doctype, query):
		query = query.where(condition)
	return query.run(as_dict=not as_list, pluck=kwargs.get("pluck"))


def get_site_conditions(doctype: str, query: QueryBuilder) -> list[Criterion]:
	"""What frappe.get_list adds besides role permissions: the hooks, the site's permission
	query scripts and the user's User Permissions."""
	engine = Engine()
	engine.user = frappe.session.user
	engine.doctype = engine.permission_doctype = doctype
	engine.reference_doctype = None
	engine.ignore_user_permissions = False
	engine.query = query
	table = frappe.qb.DocType(doctype)
	return [
		*engine.get_permission_query_conditions(doctype, table),
		*engine.get_user_permission_conditions(doctype, table),
	]


def get_user_query_conditions(user: str | None = None) -> str:
	"""Learners list and search only themselves, not every account on the site."""
	user = user or frappe.session.user
	if not Member(user).is_learner_only:
		return ""
	return f"`tabUser`.`name` = {frappe.db.escape(user)}"


# email-ids: learners may list their notifications and user groups through REST once no user ID is an email.
def get_hidden_query_conditions(user: str | None = None, **kwargs: Any) -> str:
	"""Learners list nothing of HIDDEN_FROM_LEARNERS through Frappe."""
	return "1 = 0" if Member(user or frappe.session.user).is_learner_only else ""


@frappe.whitelist(methods=["GET", "POST"])
def get_names_for_mentions(search_term: str, page_length: int = 10) -> list[dict[str, Any]]:
	"""Frappe's @mention search, which lists users with their emails, only for those who may
	read User anyway; search_mentions for other staff, and nothing for learners."""
	if Member().is_learner_only:
		return []
	if not frappe.only_has_select_perm("User"):
		return search.get_names_for_mentions(search_term, page_length)
	return search_mentions(search_term, min(cint(page_length), search.MAX_MENTIONS_PAGE_LENGTH))


@frappe.whitelist(methods=["GET", "POST"])
def get_user_info_for_viewers(users: str | list[str]) -> dict[str, Any]:
	"""Frappe's Desk viewer list, which names users with their emails; nothing for learners."""
	if Member().is_learner_only:
		return {}
	return load.get_user_info_for_viewers(users)


@frappe.whitelist(methods=["GET", "POST"])
def get_recipient_avatars(emails: str | list[str]) -> dict[str, Any]:
	"""Frappe's avatars for email recipients, which name users by email; nothing for learners."""
	if Member().is_learner_only:
		return {"user_info": {}, "contact_images": {}}
	return frappe_email.get_recipient_avatars(emails)


@frappe.whitelist(methods=["POST"])
@wraps(email.make)
def make_communication(*args: Any, **kwargs: Any) -> dict[str, str]:
	"""Frappe's email.make, refused to learners. A share grants `email` past every
	permission hook, so a document shared with a learner would let them mail anyone."""
	if Member().is_learner_only:
		frappe.throw(_("Learners cannot send email from records."), frappe.PermissionError)
	return email.make(*args, **kwargs)


MAKE_CODE = inspect.unwrap(email.make).__code__


def refuse_learner_mail(doc: Document, method: str | None = None) -> None:
	"""Communication before_insert: email.make refused to learners by whatever module path a
	request names it; the override in hooks.py matches only the paths it lists. Mail Frappe
	sends for a learner's action, such as a Notification, goes through `_make` and stays."""
	if is_called_from(MAKE_CODE) and Member().is_learner_only:
		frappe.throw(_("Learners cannot send email from records."), frappe.PermissionError)


def is_called_from(code: CodeType) -> bool:
	frame = sys._getframe(1)
	while frame:
		if frame.f_code is code:
			return True
		frame = frame.f_back
	return False


def set_learner_defaults(doc: User, method: str | None = None) -> None:
	"""User before_save, once the roles are known: a new learner logs in to LMS, not Desk,
	until they get a role outside LMS."""
	if doc.is_new() and is_learner(doc):
		doc.set("default_app", doc.get("default_app") or "lms")
		return
	before = doc.get_doc_before_save()
	works_in_desk = {row.role for row in doc.roles} - {*AUTOMATIC_ROLES, *LMS_ROLES}
	if doc.get("default_app") == "lms" and works_in_desk and before and is_learner(before):
		doc.set("default_app", "")


def is_learner(doc: Document) -> bool:
	return {row.role for row in doc.roles} - set(AUTOMATIC_ROLES) <= {Role.STUDENT}


def turn_off_event_digest(doc: User, method: str | None = None) -> None:
	"""User after_insert: Frappe mails every System User the day's Public events, staff ones too."""
	if doc.name and Member(doc.name).is_learner_only:
		frappe.db.set_value("Notification Settings", doc.name, "enable_email_event_reminders", 0)
