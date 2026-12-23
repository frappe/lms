"""Settings > Members: list, add, edit and remove people."""

from typing import TypedDict

import frappe
from frappe import _
from frappe.core.doctype.user.user import User
from frappe.permissions import AUTOMATIC_ROLES

from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.list_filters import resolve_page_length
from lms.lms.roles import LMS_ROLES, MODERATOR_ROLES, Member

# Matches SETTINGS_PAGE_LENGTH in the frontend, which pages `start` by this.
MEMBERS_PAGE_LENGTH = 13


MEMBER_FIELDS = ["name", "email", "full_name", "user_image", "username", "last_active"]


class NewMember(TypedDict):
	name: str
	email: str
	full_name: str | None
	username: str | None


class UpdatedMember(TypedDict):
	name: str
	full_name: str | None


class MemberRow(TypedDict):
	name: str
	email: str
	full_name: str | None
	user_image: str | None
	username: str | None
	last_active: str | None
	roles: list[str]


MEMBER_PROFILE_FIELDS = ("first_name", "last_name", "username", "phone", "mobile_no", "location", "bio")


@frappe.whitelist(methods=["GET"])
def get_member(member: str) -> MemberRow:
	"""One member (enabled or not) with their LMS roles, for the member edit form. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	member = member.strip()
	if not member or member in ("Administrator", "Guest"):
		frappe.throw(_("Invalid member."), frappe.ValidationError)

	row = frappe.db.get_value("User", member, MEMBER_FIELDS, as_dict=True)
	if not row:
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)
	row.roles = Member(row.name).lms_roles
	return row


@frappe.whitelist(methods=["GET"])
def get_members(
	start: int = 0,
	search: str | None = None,
	role: str = "All",
	limit_page_length: int | str | None = None,
) -> list[MemberRow]:
	"""Enabled members with their LMS roles, filtered by `role` and a name/email `search`. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	if role not in ("All", *LMS_ROLES):
		frappe.throw(_("Invalid role filter."), frappe.ValidationError)

	filters = [["enabled", "=", 1], ["name", "not in", ["Administrator", "Guest"]]]
	if role != "All":
		filters.append(["Has Role", "role", "=", role])
	or_filters = {"full_name": ["like", f"%{search}%"], "email": ["like", f"%{search}%"]} if search else {}

	members = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=MEMBER_FIELDS,
		page_length=resolve_page_length(limit_page_length, default=MEMBERS_PAGE_LENGTH),
		start=start,
	)
	for member in members:
		member.roles = Member(member.name).lms_roles
	return members


@frappe.whitelist(methods=["POST"])
def add_member(
	email: str,
	first_name: str | None = None,
	last_name: str | None = None,
	profile: dict | str | None = None,
) -> NewMember:
	"""Add a learner from the members screens. Moderators have no create on User,
	so this is the one way in, and it gives no role but LMS Student. The profile is
	saved in the same request, so a failed save adds nobody."""
	frappe.only_for(MODERATOR_ROLES)
	# Lowercased as User names are, so the duplicate check below matches them.
	email = (email or "").strip().lower()
	# validate_email_address returns every valid address it finds, joined by
	# commas, so a list of addresses would pass a plain truth check.
	if "," in email or frappe.utils.validate_email_address(email) != email:
		frappe.throw(_("Enter a valid email address."))
	if frappe.db.exists("User", {"email": email}):
		frappe.throw(_("{0} is already a member.").format(frappe.bold(email)), frappe.DuplicateEntryError)

	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": (first_name or "").strip() or None,
			"last_name": (last_name or "").strip() or None,
		}
	)
	set_member_profile(user, profile)
	# nosemgrep: lms-unjustified-ignore-permissions - Moderators add members here only; the user gets only LMS Student
	user.insert(ignore_permissions=True)
	return {"name": user.name, "email": user.email, "full_name": user.full_name, "username": user.username}


@frappe.whitelist(methods=["POST"])
def update_member(member: str, profile: dict | str) -> UpdatedMember:
	"""Save the profile fields the members screen edits. Email, password and the
	rest of the account stay out of reach; roles go through set_member_roles."""
	frappe.only_for(MODERATOR_ROLES)
	if member in ("Administrator", "Guest") or not frappe.db.exists("User", member):
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)
	check_can_manage_member(member)

	user = frappe.get_doc("User", member)
	set_member_profile(user, profile)
	# nosemgrep: lms-unjustified-ignore-permissions - Moderators edit only the profile fields above, never a System Manager's
	user.save(ignore_permissions=True)
	return {"name": user.name, "full_name": user.full_name}


def set_member_profile(user: User, profile: dict | str | None) -> None:
	"""Copy only the profile fields onto the user; the rest of the account stays as it is."""
	profile = frappe.parse_json(profile) or {}
	user.update({field: profile[field] for field in MEMBER_PROFILE_FIELDS if field in profile})
	user.bio = sanitize_rich_text(user.bio)


def check_can_manage_member(member: str, *, deleting: bool = False) -> None:
	"""A Moderator manages only LMS people: not anyone holding another app's Desk role, and
	deletes only accounts with no role outside LMS. A System Manager manages anyone."""
	if Member().is_site_administrator:
		return
	person = Member(member)
	other_roles = person.roles - {*AUTOMATIC_ROLES, *LMS_ROLES}
	if deleting:
		blocked = bool(other_roles)
	else:
		blocked = any(frappe.get_cached_value("Role", role, "desk_access") for role in other_roles)
	if blocked:
		frappe.throw(_("Only a System Manager can change this account."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def set_member_roles(member: str, roles: list[str]) -> list[str]:
	"""Make `member`'s LMS roles exactly `roles` and return the roles they now hold.

	Moderators only; a System Manager's roles only by a System Manager. All or nothing:
	one request, one transaction.
	"""
	frappe.only_for(MODERATOR_ROLES)
	if not isinstance(member, str) or member in frappe.STANDARD_USERS or not frappe.db.exists("User", member):
		frappe.throw(_("Member {0} does not exist.").format(member), frappe.DoesNotExistError)
	wanted = set(roles)
	if not wanted <= set(LMS_ROLES):
		frappe.throw(_("You do not have permission to modify this role."), frappe.PermissionError)
	check_can_manage_member(member)

	Member(member).grant(*[role for role in LMS_ROLES if role in wanted])
	Member(member).revoke(*[role for role in LMS_ROLES if role not in wanted])
	return Member(member).lms_roles


@frappe.whitelist(methods=["POST"])
def delete_member(user: str) -> bool:
	"""Delete a member's account. Moderators only; never yourself, and a System Manager only by a System Manager."""
	frappe.only_for(MODERATOR_ROLES)
	if user in ("Administrator", "Guest", frappe.session.user):
		frappe.throw(_("This user cannot be deleted."), frappe.PermissionError)
	if not frappe.db.exists("User", user):
		frappe.throw(_("User {0} does not exist.").format(user))
	check_can_manage_member(user, deleting=True)
	# nosemgrep: lms-unjustified-ignore-permissions - only_for and check_can_manage_member are the gate; a Moderator holds no User delete DocPerm
	frappe.delete_doc("User", user, ignore_permissions=True)
	frappe.clear_cache(user=user)
	return True
