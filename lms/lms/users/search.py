"""Finding people by name or username, without showing emails."""

import frappe
from frappe.client import PAGE_LENGTH_FOR_LINK_VALIDATION
from frappe.core.doctype.user.user import user_query as frappe_user_query
from pypika.queries import QueryBuilder

from lms.lms.access.site import limit_to_visible_users
from lms.lms.roles import Member
from lms.lms.utils import get_lms_route


# Frappe's User link search calls this through the standard_queries hook.
@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def user_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list:
	"""The User Link search (standard_queries). Frappe's, which matches and returns emails, only
	for those who may read User anyway; everyone else gets search_user_ids."""
	if not frappe.only_has_select_perm("User"):
		return frappe_user_query(doctype, txt, searchfield, start, page_len, filters)
	filters = dict(filters or {})
	ignore_user_type = filters.pop("ignore_user_type", None)
	if filters and not ignore_user_type:
		filters = {"user_type": ["!=", "Website User"], **filters}
	# get_list, unlike get_all, also applies the caller's User Permissions.
	allowed = frappe.get_list("User", filters=filters, fields=["name"], run=False)
	fields = ["name", "full_name", "username"]
	# Desk checks a picked user by searching for its ID, which a typed search never matches.
	exact_id = txt if page_len == PAGE_LENGTH_FOR_LINK_VALIDATION else None
	return get_users(txt, start, page_len, fields, exact_id=exact_id, allowed=allowed)


# A search_link query, which Frappe calls by its dotted path.
@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def search_user_ids(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list[tuple[str, str, str]]:
	"""Users as (user ID, full name, username), for Link fields that store user IDs: Desk's,
	and the Moderator settings pickers. An Evaluator Schedule search lists evaluators only.
	Matched as in get_users; those who may read User also find a user by exact ID, which is
	how a picker shows the name of the user it holds."""
	conditions = []
	if doctype == "Evaluator Schedule":
		conditions.append(["name", "in", frappe.get_all("Evaluator Schedule", pluck="name")])
	exact_id = None if frappe.only_has_select_perm("User") else txt
	return get_users(txt, start, page_len, ["name", "full_name", "username"], conditions, exact_id)


# A search_link query, which Frappe calls by its dotted path.
@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def search_users(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list[tuple[str, str]]:
	"""Users as (username, full name), for the LMS pickers, which hold usernames."""
	return get_users(txt, start, page_len, ["username", "full_name"])


def get_users(
	txt: str,
	start: int,
	page_len: int,
	fields: list[str],
	conditions: list | None = None,
	exact_id: str | None = None,
	allowed: QueryBuilder | None = None,
) -> list[tuple]:
	"""Enabled users matched on the full name or username, never on the user ID or email,
	which are the same for users created before Frappe v17. Link `filters` are ignored, as a
	filter on email would test an address. Learners find only themselves."""
	conditions = [
		*(conditions or []),
		["enabled", "=", 1],
		["username", "is", "set"],
		["name", "not in", frappe.STANDARD_USERS],
	]
	if Member().is_learner_only:  # v16: learners reach these searches there
		conditions.append(["name", "=", frappe.session.user])
	or_filters = [["full_name", "like", f"%{txt}%"], ["username", "like", f"%{txt}%"]]
	if exact_id:
		or_filters.append(["name", "=", exact_id])
	query = frappe.get_all(
		"User",
		filters=conditions,
		or_filters=or_filters,
		fields=fields,
		order_by="full_name asc",
		limit_start=start,
		limit_page_length=page_len,
		run=False,
	)
	if allowed:
		return query.where(frappe.qb.DocType("User").name.isin(allowed)).run()
	return limit_to_visible_users(query).run()


def search_mentions(search_term: str, page_length: int) -> list[dict]:
	"""Frappe's @mention list, matched on the full name or username, without emails. The id is
	the user ID, which Frappe's mention notifications need."""
	users = frappe.get_all(
		"User",
		filters={
			"enabled": 1,
			"allowed_in_mentions": 1,
			"user_type": "System User",
			"username": ["is", "set"],
			"name": ["not in", frappe.STANDARD_USERS],
		},
		or_filters=[["full_name", "like", f"%{search_term}%"], ["username", "like", f"%{search_term}%"]],
		fields=["name", "username", "full_name"],
		order_by="full_name asc",
		limit_page_length=page_length,
	)
	return [
		{
			"id": user.name,
			"value": user.full_name or user.username,
			"link": get_lms_route(f"user/{user.username}"),
		}
		for user in users
	]
