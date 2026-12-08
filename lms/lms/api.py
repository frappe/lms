"""API methods for the LMS."""

import json

import frappe
from frappe import _
from frappe.utils import (
	cint,
)

from lms.lms.roles import (
	LMS_ROLES,
	MODERATOR_ROLES,
	STAFF_ROLES,
	Member,
)


def check_app_permission():
	"""Check if the user has permission to access the app."""
	if frappe.session.user == "Administrator":
		return True

	return Member().has_lms_role


@frappe.whitelist(methods=["POST"])
def clear_demo_data() -> None:
	"""Remove the example course, batch and sample learners setup created. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	if not frappe.db.get_single_value("LMS Settings", "demo_data_present"):
		frappe.throw(_("This site has no demo data to clear."))
	from lms.demo.demo_data import clear_demo_data as clear

	clear()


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

	users_with_roles = frappe.get_all(
		"Has Role",
		filters={"role": ["in", roles], "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)

	if not users_with_roles:
		return []

	filters = [
		["name", "in", users_with_roles],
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

	results = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["username", "full_name", "user_image"],
		limit_page_length=limit,
		order_by="full_name asc",
	)

	return [
		{
			"value": r.username,
			"description": r.full_name or r.username,
			"label": r.full_name or r.username,
			"user_image": r.user_image,
		}
		for r in results
	]
