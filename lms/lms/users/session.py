"""What the app knows about the signed-in user."""

import frappe
from frappe.integrations.frappe_providers.frappecloud_billing import current_site_info, is_fc_site
from frappe.utils import cint

from lms.lms.roles import Member


@frappe.whitelist(methods=["POST"])
def hide_profile_nudge() -> None:
	"""Stop showing the "Complete your profile" card to the caller."""
	if frappe.session.user == "Guest":
		return
	frappe.defaults.set_user_default("lms_hide_profile_nudge", 1)


@frappe.whitelist(methods=["GET"])
def get_user_info() -> frappe._dict | None:
	"""The signed-in user's profile and what LMS lets them do; None for guests."""
	if frappe.session.user == "Guest":
		return None

	user = frappe._dict(
		frappe.db.get_value(
			"User",
			frappe.session.user,
			[
				"name",
				"email",
				"enabled",
				"user_image",
				"full_name",
				"username",
				"bio",
				"headline",
				"last_login",
			],
			as_dict=True,
		)
	)
	member = Member(user.name)
	user.roles = sorted(member.roles)
	user.is_instructor = member.is_instructor
	user.is_moderator = member.is_moderator
	user.is_evaluator = member.is_evaluator
	user.is_student = not (member.is_instructor or member.is_moderator or member.is_evaluator)
	user.is_system_manager = member.is_site_administrator
	user.is_learner_only = member.is_learner_only
	user.hide_profile_nudge = cint(frappe.defaults.get_user_default("lms_hide_profile_nudge"))
	user.is_fc_site = is_fc_site()
	# Someone signed in without an LMS role is treated as a guest.
	user.has_lms_role = Member().has_lms_role or user.is_system_manager
	user.sitename = frappe.local.site
	user.developer_mode = frappe.conf.developer_mode
	if user.is_fc_site and user.is_system_manager:
		user.site_info = current_site_info()
	user.cloud_settings = get_cloud_settings_context()
	user.can_use_flow = can_use_flow()
	return user


def get_cloud_settings_context() -> dict:
	try:
		from frappe.integrations.frappe_providers.cloud_settings import get_boot_context
	except ImportError:
		# Frappe without Cloud Settings is older than any Frappe Cloud v2 site.
		return {"enabled": False}
	return get_boot_context()


def can_use_flow() -> bool:
	"""Matches the check Frappe's Flow launcher makes before adding its panel to the page."""
	return bool(frappe.db.exists("DocType", "Flow Session")) and frappe.has_permission("Flow Session", "read")
