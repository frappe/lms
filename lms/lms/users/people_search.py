"""Picking the people of a course or batch."""

import json

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.access.authored import owns
from lms.lms.access.site import limit_to_visible_users
from lms.lms.people import (
	OWNER_SITE_ROLE,
	ROLES_BY_DOCTYPE,
	can_own,
	is_eligible,
	owner_message,
	role_site_roles,
)
from lms.lms.roles import LMS_ROLES, MODERATOR_ROLES, STAFF_ROLES, Member


@frappe.whitelist(methods=["POST"])
def change_owner(doctype: str, name: str, owner: str) -> str:
	"""Hands a course or batch to another LMS Instructor."""
	if doctype not in ROLES_BY_DOCTYPE:
		frappe.throw(_("Not found."), frappe.DoesNotExistError)
	# First, so a refusal does not tell a hidden record from a missing one.
	if not owns(doctype, name):
		frappe.throw(_("Only the owner or a Moderator can change the owner."), frappe.PermissionError)
	if not frappe.db.exists(doctype, name):
		frappe.throw(_("Not found."), frappe.DoesNotExistError)
	if not frappe.db.exists("User", {"name": owner, "enabled": 1}) or not can_own(doctype, owner):
		frappe.throw(owner_message(doctype))
	frappe.db.set_value(doctype, name, "owner", owner)
	return owner


@frappe.whitelist(methods=["POST"])
def get_people_details(users: str | list, doctype: str) -> list[dict]:
	"""Name, avatar and the People roles each user may hold on `doctype`, for the People settings.
	Only for users already on a record of `doctype`, as its owner or in its People."""
	frappe.only_for(STAFF_ROLES)
	if doctype not in ROLES_BY_DOCTYPE:
		frappe.throw(_("Invalid doctype."))
	users = [user for user in frappe.parse_json(users) or [] if isinstance(user, str)][:100]
	if not users:
		return []
	assigned = frappe.get_all(
		"LMS Role Assignment",
		filters={"parenttype": doctype, "parentfield": "people", "member": ("in", users)},
		pluck="member",
	)
	owners = frappe.get_all(doctype, filters={"owner": ("in", users)}, pluck="owner")
	details = frappe.get_all(
		"User",
		filters={"name": ("in", {*assigned, *owners, ""})},
		fields=["name", "full_name", "username", "user_image"],
	)
	for user in details:
		user.eligible_roles = [
			role for role in ROLES_BY_DOCTYPE[doctype] if is_eligible(user.name, role, doctype)
		]
	return details


def get_eligible_site_roles(doctype: str, role: str | None = None) -> set[str]:
	"""The site roles that may hold `role` on `doctype`: a People role, "owner", or
	any People role when blank."""
	if doctype not in ROLES_BY_DOCTYPE:
		frappe.throw(_("Invalid doctype."))
	if role == "owner":
		return {*MODERATOR_ROLES, OWNER_SITE_ROLE[doctype]}
	roles = ROLES_BY_DOCTYPE[doctype] if role is None else (role,)
	if not set(roles) <= set(ROLES_BY_DOCTYPE[doctype]):
		frappe.throw(_("Invalid role."))
	return set().union(*(role_site_roles(doctype, each) for each in roles))


@frappe.whitelist(methods=["POST"])
def search_people(
	doctype: str,
	role: str | None = None,
	txt: str = "",
	start: int = 0,
	page_len: int = 20,
	names: str | list | None = None,
) -> list[dict]:
	"""Enabled users the People pickers offer for `role` on `doctype`, matched on full name
	or username. Email only for Moderators (lms.lms.learner_access). `names` looks those
	users up instead of matching `txt`."""
	frappe.only_for(STAFF_ROLES)
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))
	filters = [
		["Has Role", "role", "in", get_eligible_site_roles(doctype, role)],
		["enabled", "=", 1],
		["name", "not in", ("Administrator", "Guest")],
	]
	or_filters = [["full_name", "like", f"%{txt}%"], ["username", "like", f"%{txt}%"]]
	if names:
		names = [name for name in frappe.parse_json(names) if isinstance(name, str)]
		filters.append(["name", "in", names or [""]])
		or_filters, start, page_len = None, 0, len(names)
	query = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["name", "full_name", "username", "user_image", *(["email"] if Member().is_moderator else [])],
		distinct=True,
		order_by="full_name asc",
		limit_start=cint(start),
		limit=min(max(cint(page_len), 1), 20),
		run=False,
	)
	return limit_to_visible_users(query).run(as_dict=True)


# The frappectl skill calls it, and frappectl sends GET on a read-only session.
@frappe.whitelist(methods=["GET", "POST"])
def search_users_by_role(
	txt: str = "",
	roles: str | list | None = None,
	page_length: int = 10,
	names: str | list | None = None,
) -> list[dict]:
	"""Users with `roles` in search_link format, each named by username, never by user ID
	or email: for users created before Frappe v17 the ID is the email. `txt` matches the full
	name or username; `names`, a list of usernames, skips the match and returns those users."""
	frappe.only_for(STAFF_ROLES)
	if not roles:
		return []

	if isinstance(roles, str):
		roles = json.loads(roles)

	if isinstance(names, str):
		names = json.loads(names)

	invalid_roles = set(roles) - set(LMS_ROLES)
	if invalid_roles:
		frappe.throw(_("Cannot search for roles: {0}").format(", ".join(invalid_roles)))

	filters = [
		["Has Role", "role", "in", roles],
		["name", "not in", ["Administrator", "Guest"]],
		["enabled", "=", 1],
		["username", "is", "set"],
	]
	or_filters = None
	limit = min(cint(page_length) or 10, 50)
	if names:
		filters.append(["username", "in", names[:50]])
	else:
		or_filters = [
			["full_name", "like", f"%{txt}%"],
			["username", "like", f"%{txt}%"],
		]

	query = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["username", "full_name", "user_image"],
		distinct=True,
		limit_page_length=limit,
		order_by="full_name asc",
		run=False,
	)
	results = limit_to_visible_users(query).run(as_dict=True)

	return [
		{
			"value": r.username,
			"description": r.full_name or r.username,
			"label": r.full_name or r.username,
			"user_image": r.user_image,
		}
		for r in results
	]
