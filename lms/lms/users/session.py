"""What the app knows about the signed-in user."""

from typing import NotRequired, TypedDict

import frappe
from frappe.integrations.frappe_providers.frappecloud_billing import current_site_info, is_fc_site
from frappe.utils import cint

from lms.lms.learner_methods import allow_learners
from lms.lms.roles import Member


class UserInfo(TypedDict):
	name: str
	email: str
	enabled: int
	user_image: str | None
	full_name: str | None
	username: str | None
	bio: str | None
	headline: str | None
	last_login: str | None
	roles: list[str]
	is_instructor: bool
	is_moderator: bool
	is_evaluator: bool
	is_student: bool
	is_system_manager: bool
	hide_profile_nudge: int
	is_fc_site: bool
	has_lms_role: bool
	sitename: str
	developer_mode: int | bool | None
	site_info: NotRequired[dict | None]
	cloud_settings: dict
	can_use_flow: bool
	can_create_course: bool
	can_create_batch: bool
	can_create_program: bool
	can_review_assessments: bool
	can_grade_assignments: bool
	can_publish: bool
	can_author_assessments: bool
	can_manage_settings: bool
	can_manage_learning: bool
	can_manage_members: bool
	can_manage_all_records: bool
	can_set_availability: bool
	can_list_all_batches: bool


@allow_learners
@frappe.whitelist(methods=["POST"])
def hide_profile_nudge() -> None:
	"""Stop showing the "Complete your profile" card to the caller."""
	if frappe.session.user == "Guest":
		return
	frappe.defaults.set_user_default("lms_hide_profile_nudge", 1)


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_user_info() -> UserInfo | None:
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
	# One grant per capability; the client never reads roles to decide access.
	authors = member.is_instructor or member.is_moderator
	user.can_create_course = user.can_create_batch = user.can_create_program = authors
	# A System Manager counts as a Moderator.
	user.can_publish = user.can_manage_learning = member.is_moderator
	user.can_manage_members = user.can_manage_all_records = member.is_moderator
	user.can_author_assessments = authors or member.is_evaluator
	user.can_manage_settings = user.is_system_manager
	user.can_set_availability = member.is_evaluator
	user.can_list_all_batches = member.is_staff
	user.can_review_assessments = authors or member.is_evaluator
	# Matches enforce_grading_permission: an LMS Instructor alone may not grade.
	user.can_grade_assignments = member.is_moderator or member.is_evaluator or user.is_system_manager
	return user


def get_cloud_settings_context() -> dict:
	try:
		from frappe.integrations.frappe_providers.cloud_settings import get_boot_context
	except ImportError:
		# Frappe without Cloud Settings is older than any Frappe Cloud v2 site.
		return {"enabled": False}
	return get_boot_context()


def can_use_flow() -> bool:
	"""Whether the caller may start a chat. Learners only read the sessions their lessons open."""
	return bool(frappe.db.exists("DocType", "Flow Session")) and frappe.has_permission(
		"Flow Session", "create"
	)
