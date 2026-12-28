"""What a learner may not do beyond Frappe's own limits on Website Users, and how LMS methods
read records for them.

A user's ID may be an email (always before Frappe v17, and for existing users after it), so any
API that returns an ID may return an email. Learners and guests hold no DocPerm on LMS doctypes,
since REST would hand them `owner` and `modified_by`; LMS methods read for them through
`can_read` / `get_readable_list` and name people by username, full name and image. Staff keep
Desk and its emails. `grep -rn "email-ids:" lms` lists what can relax once no ID is an email.

Frappe v16 lets a Website User call any whitelisted method. `grep -rn "v16:" lms` lists the
guards for methods v17 refuses them; they go when v16 support does.
"""

import mimetypes
import os
from typing import Any

import frappe
from frappe import _
from frappe import email as frappe_email
from frappe.database.query import Engine
from frappe.desk import search
from frappe.desk.form import load
from frappe.desk.notifications import extract_mentions
from frappe.model.document import Document
from frappe.permissions import get_role_permissions, has_user_permission
from frappe.utils import cint
from pypika.queries import QueryBuilder
from pypika.terms import Criterion

from lms.lms.roles import Member
from lms.lms.users.search import search_mentions

# Every signed-in user may read these, through Frappe's "All" role.
# Notification Log: `from_user` names another user. Learners read theirs through lms.lms.notifications.get_notifications.
# Event: a public one lists its participants' emails; LMS shows a learner their classes itself.
# Tag: any user may add one, and a tag names its creator.
HIDDEN_FROM_LEARNERS = ("Notification Log", "Event", "Tag")
# A browser runs these as a page when opened from the site's own domain.
ACTIVE_FILE_EXTENSIONS = frozenset(
	{".html", ".htm", ".xhtml", ".shtml", ".svg", ".svgz", ".xml", ".xsl", ".xslt", ".js", ".mjs", ".mht"}
)
ACTIVE_FILE_TYPES = frozenset(
	{
		"text/html",
		"application/xhtml+xml",
		"image/svg+xml",
		"text/xml",
		"application/xml",
		"text/javascript",
		"application/javascript",
	}
)
ACTIVE_FILE_STARTS = (b"<svg", b"<html", b"<!doctype", b"<?xml", b"<script")


def has_hidden_permission(
	doc: Document, ptype: str | None = None, user: str | None = None, debug: bool = False
) -> bool:
	"""Learners reach nothing of HIDDEN_FROM_LEARNERS."""
	return not Member(user).is_learner_only


# email-ids: learners and guests may get read DocPerms back once no user ID is an email;
# these two then reduce to frappe.has_permission and frappe.get_list.
def can_read(doctype: str, doc: str | Document, user: str | None = None) -> bool:
	"""``frappe.has_permission(doctype, "read", doc)``. Learners and guests hold no read
	DocPerm on LMS doctypes, since REST hands every reader `owner` and `modified_by`, so
	for them the doctype's has_permission hooks alone answer; no LMS hook, no read."""
	if get_role_permissions(doctype, user=user).get("read"):
		return frappe.has_permission(doctype, "read", doc=doc, user=user)
	if isinstance(doc, str):
		# Child tables load only if a hook reads them.
		doc = frappe.get_lazy_doc(doctype, doc)
	if not has_user_permission(doc, user=user):
		return False
	hooks = frappe.get_hooks("has_permission").get(doctype, [])
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-codeinjection-eval - hook paths come from installed apps' hooks.py
	return has_lms_hook(hooks) and all(frappe.call(hook, doc=doc, ptype="read", user=user) for hook in hooks)


def get_readable_list(doctype: str, **kwargs: Any) -> list:
	"""``frappe.get_list``. Learners and guests, who hold no read DocPerm (see
	:func:`can_read`), get the doctype's permission_query_conditions hooks instead,
	and no permlevel filtering: ask only for fields a learner may read. No LMS hook, no rows."""
	if get_role_permissions(doctype).get("read"):
		return frappe.get_list(doctype, **kwargs)
	hooks = frappe.get_hooks("permission_query_conditions").get(doctype, [])
	if not has_lms_hook(hooks):
		return []
	as_list = kwargs.pop("as_list", False)
	query = frappe.get_all(doctype, run=False, **kwargs)
	for condition in get_site_conditions(doctype, query):
		query = query.where(condition)
	return query.run(as_dict=not as_list, pluck=kwargs.get("pluck"))


def has_lms_hook(hooks: list[str]) -> bool:
	"""Another app's hook alone, such as Frappe's for a public Note, narrows its DocPerms and
	opens nothing without them."""
	return any(hook.startswith("lms.") for hook in hooks)


def get_site_conditions(doctype: str, query: QueryBuilder) -> list[Criterion]:
	"""What frappe.get_list adds besides role permissions: the hooks, the site's permission
	query scripts and the user's User Permissions. No Frappe branch offers a public function for
	this, so it drives Engine; test_site_conditions_use_engine_methods pins the names it relies on."""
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


def refuse_learner_assignment(doc: Document, method: str | None = None) -> None:
	"""ToDo validate: an assignment notifies its user, by mail too, with the assigner's own HTML,
	and posts "<assigner> assigned ..." as a comment on the document it names."""
	if not Member().is_learner_only:
		return
	if doc.allocated_to and doc.allocated_to != frappe.session.user:
		frappe.throw(_("Learners cannot assign to other users."), frappe.PermissionError)
	if doc.assigned_by and doc.assigned_by != frappe.session.user:
		frappe.throw(_("Learners cannot assign in the name of other users."), frappe.PermissionError)
	has_reference = doc.reference_type and doc.reference_name
	if has_reference and frappe.db.exists(doc.reference_type, doc.reference_name):
		if not can_read(doc.reference_type, doc.reference_name):
			frappe.throw(_("Learners cannot assign on a document they cannot read."), frappe.PermissionError)


def refuse_learner_active_content(doc: Document, method: str | None = None) -> None:
	"""File before_validate: a learner's upload that a browser would run as a page, by name,
	by type or by what it starts with, on the site's own domain. Staff keep theirs; a site's
	`Allowed File Extensions` in System Settings narrows every user's."""
	if doc.is_folder or not Member().is_learner_only:
		return
	for name in (doc.file_name, doc.file_url):
		extension = os.path.splitext((name or "").split("?")[0])[1].lower()
		if extension in ACTIVE_FILE_EXTENSIONS or mimetypes.guess_type(name or "")[0] in ACTIVE_FILE_TYPES:
			frappe.throw(_("Learners cannot upload files that a browser runs."), frappe.PermissionError)
	content = doc.get("content") or b""
	start = (content.encode() if isinstance(content, str) else content)[:512].lstrip(b"\xef\xbb\xbf \t\r\n")
	if start.lower().startswith(ACTIVE_FILE_STARTS):
		frappe.throw(_("Learners cannot upload files that a browser runs."), frappe.PermissionError)


# v16: v17 refuses learners frappe.share.add.
def refuse_learner_share(doc: Document, method: str | None = None) -> None:
	"""DocShare validate: a share with notify=1 notifies its user with the document's title,
	which the sharer wrote. Frappe's own shares, such as a new User with itself, carry the flag."""
	if not doc.flags.ignore_share_permission and Member().is_learner_only:
		frappe.throw(_("Learners cannot share documents."), frappe.PermissionError)


# v16: v17 refuses learners frappe.desk.form.utils.add_comment.
def refuse_learner_mention(doc: Document, method: str | None = None) -> None:
	"""Comment validate: an @mention notifies its user with the comment's own HTML."""
	if extract_mentions(doc.content or "") and Member().is_learner_only:
		frappe.throw(_("Learners cannot mention other users."), frappe.PermissionError)


# email-ids: learners may list their notifications and user groups through REST once no user ID is an email.
def get_hidden_query_conditions(user: str | None = None, **kwargs: Any) -> str:
	"""Learners list nothing of HIDDEN_FROM_LEARNERS through Frappe."""
	return "1 = 0" if Member(user or frappe.session.user).is_learner_only else ""


# Replaces frappe.desk.search.get_names_for_mentions, which accepts both.
# v16: only there can a learner reach this and the two below.
@frappe.whitelist(methods=["GET", "POST"])
def get_names_for_mentions(search_term: str, page_length: int = 10) -> list[dict[str, Any]]:
	"""Frappe's @mention search, which lists users with their emails, only for those who may
	read User anyway; search_mentions for other staff, and nothing for learners."""
	if Member().is_learner_only:
		return []
	if not frappe.only_has_select_perm("User"):
		return search.get_names_for_mentions(search_term, page_length)
	return search_mentions(search_term, min(cint(page_length), search.MAX_MENTIONS_PAGE_LENGTH))


# Replaces frappe.desk.form.load.get_user_info_for_viewers, which accepts both.
@frappe.whitelist(methods=["GET", "POST"])
def get_user_info_for_viewers(users: str | list[str]) -> dict[str, Any]:
	"""Frappe's Desk viewer list, which names users with their emails; nothing for learners."""
	if Member().is_learner_only:
		return {}
	return load.get_user_info_for_viewers(users)


# Replaces frappe.email.get_recipient_avatars, which accepts both.
@frappe.whitelist(methods=["GET", "POST"])
def get_recipient_avatars(emails: str | list[str]) -> dict[str, Any]:
	"""Frappe's avatars for email recipients, which name users by email; nothing for learners."""
	if Member().is_learner_only:
		return {"user_info": {}, "contact_images": {}}
	return frappe_email.get_recipient_avatars(emails)
