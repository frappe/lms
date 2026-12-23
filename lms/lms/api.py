"""The apps screen permission hook (hooks.py `add_to_apps_screen`)."""

import frappe

from lms.lms.roles import Member


def check_app_permission() -> bool:
	"""Check if the user has permission to access the app."""
	if frappe.session.user == "Administrator":
		return True

	return Member().has_lms_role
