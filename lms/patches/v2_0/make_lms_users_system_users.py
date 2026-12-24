import frappe
from frappe.permissions import AUTOMATIC_ROLES
from frappe.query_builder import DocType
from pypika.terms import Criterion, ExistsCriterion, Field

from lms.install import create_lms_role
from lms.lms.roles import LMS_ROLES, Role, holds_only


def execute() -> None:
	"""LMS roles get desk access, so their holders become System Users.

	Only users whose other roles open nothing in Desk, as `Member.is_learner_only` asks.
	Done in bulk: Role.on_update would save every user one by one. For learners it also
	does what User before_insert/after_insert now do for new ones (learner_access.py):
	only someone whose one role is LMS Student lands in LMS, so another app's portal
	user, such as a Customer, keeps where they land.
	"""
	for role in LMS_ROLES:
		create_lms_role(role)

	desk_roles = set(frappe.get_all("Role", {"desk_access": 1}, pluck="name")) - set(AUTOMATIC_ROLES)
	User = DocType("User")
	HasRole = DocType("Has Role")
	NotificationSettings = DocType("Notification Settings")
	lms_users = (
		frappe.qb.from_(HasRole)
		.select(HasRole.parent)
		.where(HasRole.parenttype == "User")
		.where(HasRole.role.isin(LMS_ROLES))
	)
	frappe.qb.update(User).set(User.user_type, "System User").where(User.user_type == "Website User").where(
		User.name.isin(lms_users)
	).where(holds_none(User.name, desk_roles - set(LMS_ROLES))).run()

	learners = (
		frappe.qb.from_(User)
		.select(User.name)
		.where(User.name.isin(lms_users.where(HasRole.role == Role.STUDENT)))
		.where(holds_none(User.name, desk_roles - {Role.STUDENT}))
		.where(User.name.notin(["Administrator", "Guest"]))
		.run(pluck=True)
	)
	for start in range(0, len(learners), 1000):
		batch = learners[start : start + 1000]
		frappe.qb.update(User).set(User.default_app, "lms").where(User.name.isin(batch)).where(
			User.default_app.isnull() | (User.default_app == "")
		).where(holds_only(User.name, [Role.STUDENT])).run()
		frappe.qb.update(NotificationSettings).set(
			NotificationSettings.enable_email_event_reminders, 0
		).where(NotificationSettings.name.isin(batch)).run()
	frappe.clear_cache()


def holds_none(user: Field, roles: set[str]) -> Criterion:
	"""Query condition: `user` holds none of `roles`."""
	HasRole = DocType("Has Role")
	held = (
		frappe.qb.from_(HasRole)
		.select(HasRole.name)
		.where(HasRole.parenttype == "User")
		.where(HasRole.parent == user)
		.where(HasRole.role.isin(list(roles) or [""]))
	)
	return ExistsCriterion(held).negate()
