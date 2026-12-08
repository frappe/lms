"""API methods for the LMS."""

import frappe
from frappe import _

from lms.lms.roles import (
	MODERATOR_ROLES,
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
