"""Copies of the frappe.utils helpers that map between users and emails.

Frappe added them in 16.62.0. LMS keeps its own copies so it loads on any Frappe 16.
"""

from collections.abc import Iterable

import frappe
from frappe.utils import get_formatted_email


def get_email_address(user: str | None = None) -> str | None:
	"""Return the user's email, or None if the user does not exist. An empty `user` means the session user."""
	return frappe.get_cached_value("User", user or frappe.session.user, "email")


def get_email_addresses(users: Iterable[str | None], *, enabled: bool | None = True) -> set[str]:
	"""Return the emails of the given users, leaving out Guest, missing users and users without an email."""
	users = {user for user in users if user}
	if not users:
		return set()

	filters = [["name", "in", users], ["name", "!=", "Guest"], ["email", "is", "set"]]
	if enabled is not None:
		filters.append(["enabled", "=", int(enabled)])

	return set(frappe.get_all("User", filters=filters, pluck="email"))


def get_user_by_email(
	email: str | None, *, include_standard_users: bool = False, enabled: bool | None = None
) -> str | None:
	"""Return the ID of the user with this email, or None. Administrator and Guest are left out by default."""
	if not email:
		return None

	filters = {"email": email.strip().lower()}
	if not include_standard_users:
		filters["name"] = ("not in", frappe.STANDARD_USERS)
	if enabled is not None:
		filters["enabled"] = int(enabled)

	return frappe.db.get_value("User", filters)


def get_user_display_id(user: str | None = None) -> str:
	"""Return the user's email, or the ID for Administrator, Guest and users that no longer exist."""
	user = user or frappe.session.user
	if user in frappe.STANDARD_USERS:
		return user

	return get_email_address(user) or user


def get_mail_sender(user: str | None = None) -> str | None:
	"""Return the sender for mail the user sends, `John Doe <johndoe@example.com>`, or the ID for Administrator and Guest."""
	user = user or frappe.session.user
	if user in frappe.STANDARD_USERS:
		return user

	return get_formatted_email(user) or None
