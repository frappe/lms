import frappe
from frappe.permissions import AUTOMATIC_ROLES
from pypika.terms import ExistsCriterion

from lms.install import create_lms_role
from lms.lms.roles import LMS_ROLES, STAFF_ROLES


def execute() -> None:
	"""LMS staff roles open Desk and LMS Student does not, so staff become System Users and
	learners Website Users; sites that followed develop have learners as System Users.
	Another app's Desk role keeps a System User but makes none: Wiki gives every new user one.

	Done in bulk: Role.on_update would save every user one by one. As User.on_update does, it logs
	out whoever changes type, since an open session keeps the old one."""
	for role in LMS_ROLES:
		create_lms_role(role)

	desk_roles = set(frappe.get_all("Role", {"desk_access": 1}, pluck="name")) - set(AUTOMATIC_ROLES)
	User = frappe.qb.DocType("User")
	Sessions = frappe.qb.DocType("Sessions")
	for old_type, new_type, opens_desk in (
		("Website User", "System User", holds_any(STAFF_ROLES)),
		("System User", "Website User", holds_any(desk_roles).negate()),
	):
		changes = (
			(User.user_type == old_type)
			& User.name.notin(frappe.STANDARD_USERS)
			& holds_any(LMS_ROLES)
			& opens_desk
		)
		changed_users = frappe.qb.from_(User).select(User.name).where(changes)
		frappe.qb.from_(Sessions).delete().where(Sessions.user.isin(changed_users)).run()
		frappe.qb.update(User).set(User.user_type, new_type).where(changes).run()
	frappe.clear_cache()


def holds_any(roles: set[str] | tuple[str, ...]) -> ExistsCriterion:
	"""Query condition: the User row holds one of `roles`."""
	User = frappe.qb.DocType("User")
	HasRole = frappe.qb.DocType("Has Role")
	return ExistsCriterion(
		frappe.qb.from_(HasRole)
		.select(HasRole.name)
		.where(HasRole.parenttype == "User")
		.where(HasRole.parent == User.name)
		.where(HasRole.role.isin(list(roles)))
	)
