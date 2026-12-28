from collections.abc import Iterable
from enum import StrEnum
from functools import cached_property
from typing import cast

import frappe
from frappe import _
from frappe.core.doctype.user.user import User
from frappe.permissions import AUTOMATIC_ROLES
from frappe.utils.user import is_website_user
from pypika.terms import Criterion, ExistsCriterion, Field


class Role(StrEnum):
	"""Roles LMS grants. System Manager is Frappe's, listed because LMS checks it."""

	MODERATOR = "Moderator"
	INSTRUCTOR = "LMS Instructor"
	EVALUATOR = "LMS Evaluator"
	STUDENT = "LMS Student"
	SYSTEM_MANAGER = "System Manager"


LMS_ROLES = (Role.MODERATOR, Role.INSTRUCTOR, Role.EVALUATOR, Role.STUDENT)
# A System Manager holds every right a Moderator holds, as in DocPerms.
MODERATOR_ROLES = (Role.MODERATOR, Role.SYSTEM_MANAGER)
STAFF_ROLES = (*MODERATOR_ROLES, Role.INSTRUCTOR, Role.EVALUATOR)


class Member:
	"""A site user as LMS sees them.

	Roles come from `frappe.get_roles`, so only rows on the User count, the result
	is cached per user, and Administrator holds every role, as in DocPerm checks.
	"""

	def __init__(self, user: str | None = None) -> None:
		self.user: str = user or frappe.session.user or "Guest"

	@cached_property
	def roles(self) -> frozenset[str]:
		roles: list[str] = frappe.get_roles(self.user)
		return frozenset(roles)

	def has_role(self, *roles: str) -> bool:
		"""Whether the user holds any of `roles`."""
		return not self.roles.isdisjoint(roles)

	@property
	def is_moderator(self) -> bool:
		"""Holds Moderator or System Manager, which counts as one."""
		return self.has_role(*MODERATOR_ROLES)

	@property
	def is_instructor(self) -> bool:
		return self.has_role(Role.INSTRUCTOR)

	@property
	def is_evaluator(self) -> bool:
		return self.has_role(Role.EVALUATOR)

	@property
	def is_staff(self) -> bool:
		"""Holds a STAFF_ROLES role: LMS Instructor, LMS Evaluator, Moderator or System Manager."""
		return self.has_role(*STAFF_ROLES)

	@property
	def is_student(self) -> bool:
		return self.has_role(Role.STUDENT)

	@property
	def is_site_administrator(self) -> bool:
		return self.has_role(Role.SYSTEM_MANAGER)

	@property
	def has_lms_role(self) -> bool:
		"""A System Manager may hold none of LMS_ROLES, and counts as a Moderator."""
		return self.has_role(*LMS_ROLES, Role.SYSTEM_MANAGER)

	@property
	def is_learner_only(self) -> bool:
		"""A Website User: holds no role that opens Desk, so anyone who signs up looks like this.
		A portal role, such as Customer, opens nothing in Desk, so it lifts no limit either."""
		return bool(is_website_user(self.user))

	@property
	def has_only_lms_roles(self) -> bool:
		"""Holds no role outside LMS: a learner or LMS staff, not someone who works in Desk."""
		return self.roles - set(AUTOMATIC_ROLES) <= set(LMS_ROLES)

	@property
	def lms_roles(self) -> list[str]:
		return [role for role in LMS_ROLES if role in self.roles]

	def grant(self, *roles: Role) -> None:
		"""Give the user `roles` by saving their User, so Frappe resets the user type and caches.

		Callers decide who may grant. The User save itself skips permissions, because
		Moderators manage LMS roles without being allowed to edit User documents.
		"""
		missing = [role for role in roles if role not in self.roles]
		if missing:
			self.get_user_document().add_roles(*missing)
			self.__dict__.pop("roles", None)

	def revoke(self, *roles: Role) -> None:
		"""Take `roles` away by saving the User. Callers decide who may revoke."""
		held = [role for role in roles if role in self.roles]
		if held:
			self.get_user_document().remove_roles(*held)
			self.__dict__.pop("roles", None)

	def get_user_document(self) -> User:
		user = cast(User, frappe.get_doc("User", self.user))
		# nosemgrep: lms-unjustified-ignore-permissions - only role rows change, and grant/revoke callers check who may change them
		user.flags.ignore_permissions = True
		return user


def require_learning_admin(user: str | None = None) -> None:
	"""Who runs Learning: builds skills, reads readiness, changes AI setup. A Moderator, as in DocPerms."""
	if not Member(user).is_moderator:
		frappe.throw(_("Only Learning admins can do this."), frappe.PermissionError)


def moderators_among(users: Iterable[str | None] | None) -> set[str]:
	"""The users in `users` for whom `is_moderator` holds, in one query."""
	candidates = {user for user in users or [] if user}
	if not candidates:
		return set()

	moderators: list[str] = frappe.get_all(
		"Has Role",
		filters={"parent": ("in", list(candidates)), "parenttype": "User", "role": ("in", MODERATOR_ROLES)},
		pluck="parent",
	)
	return set(moderators) | (candidates & {"Administrator"})


def holds_only(user: Field, roles: Iterable[str]) -> Criterion:
	"""Query condition: `user` holds no role outside `roles`, as `has_only_lms_roles` asks."""
	HasRole = frappe.qb.DocType("Has Role")
	other_roles = (
		frappe.qb.from_(HasRole)
		.select(HasRole.name)
		.where(HasRole.parenttype == "User")
		.where(HasRole.parent == user)
		.where(HasRole.role.notin([*roles, *AUTOMATIC_ROLES]))
	)
	return ExistsCriterion(other_roles).negate() & user.notin(["Administrator", "Guest"])
