# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.roles import LMS_ROLES, STAFF_ROLES, Member, Role

EDITOR = "Editor"
GRADER = "Grader"
LIVE_CLASS_CONDUCTOR = "Live class conductor"

GRADER_SITE_ROLE = Role.EVALUATOR

ROLES_BY_DOCTYPE = {
	"LMS Course": (EDITOR, GRADER),
	"LMS Batch": (EDITOR, LIVE_CLASS_CONDUCTOR, GRADER),
}

# The site roles a user needs to hold each People role. A Moderator may hold any.
ELIGIBLE_SITE_ROLES = {
	EDITOR: {Role.INSTRUCTOR},
	GRADER: {GRADER_SITE_ROLE},
	LIVE_CLASS_CONDUCTOR: {Role.INSTRUCTOR},
}

OWNER_SITE_ROLE = {"LMS Course": Role.INSTRUCTOR, "LMS Batch": Role.INSTRUCTOR}

STAFF_SITE_ROLES = (Role.MODERATOR, Role.INSTRUCTOR, Role.EVALUATOR)

# May hold any People role and own anything.
ADMIN_SITE_ROLES = {Role.MODERATOR, Role.SYSTEM_MANAGER}


def role_site_roles(doctype: str, role: str) -> set[str]:
	"""The site roles that may hold the People `role` on `doctype`."""
	if role == GRADER:
		# Only an LMS Evaluator grades (see can_grade), a Moderator included.
		return {GRADER_SITE_ROLE}
	return ADMIN_SITE_ROLES | ELIGIBLE_SITE_ROLES[role]


def is_eligible(user: str, role: str, doctype: str) -> bool:
	return bool(role_site_roles(doctype, role) & set(frappe.get_roles(user)))


def can_own(doctype: str, user: str) -> bool:
	site_roles = set(frappe.get_roles(user))
	return bool((ADMIN_SITE_ROLES | {OWNER_SITE_ROLE[doctype]}) & site_roles)


def can_grade(user: str | None = None) -> bool:
	"""Only an LMS Evaluator grades; an LMS Instructor manages submissions but grades none."""
	return GRADER_SITE_ROLE in frappe.get_roles(user or frappe.session.user)


def owner_message(doctype: str) -> str:
	if doctype == "LMS Batch":
		return _("Only an Instructor or a Moderator can own a batch.")
	return _("Only an Instructor or a Moderator can own a course.")


def has_role(doctype: str, name: str | None, role: str, user: str) -> bool:
	if not isinstance(name, str) or not name or not user:
		return False
	return bool(
		frappe.db.exists(
			"LMS Role Assignment",
			{"parenttype": doctype, "parent": name, "parentfield": "people", "role": role, "member": user},
		)
	)


def get_graders(course: str, batch: str | None = None) -> list[str]:
	"""The batch's Graders when the course is taken in a batch, else the course's."""
	doctype, name = ("LMS Batch", batch) if batch else ("LMS Course", course)
	return frappe.get_all(
		"LMS Role Assignment",
		filters={"parenttype": doctype, "parent": name, "parentfield": "people", "role": GRADER},
		pluck="member",
		order_by="idx asc",
	)


def get_active_graders(course: str, batch: str | None = None) -> list[str]:
	"""The Graders who can still grade, in People order: the first is booked first."""
	return [grader for grader in get_graders(course, batch) if can_grade(grader)]


def is_grader(user: str, course: str | None, batch: str | None = None) -> bool:
	"""A Grader row held by an LMS Evaluator, so a revoked site role ends grading."""
	if not user or not can_grade(user):
		return False
	if not batch:
		return has_role("LMS Course", course, GRADER, user)
	if course and not frappe.db.exists(
		"Batch Course", {"parent": batch, "parenttype": "LMS Batch", "course": course}
	):
		return False
	return has_role("LMS Batch", batch, GRADER, user)


class PeopleTable:
	"""Keeps a course's or batch's `people` valid and derives the hidden instructors field
	from it. People is what Desk and the LMS edit, and the only record of who grades."""

	def __init__(self, doc):
		self.doc = doc
		self.stored = None if doc.is_new() else doc.get_doc_before_save()

	def sync(self):
		self.adopt_legacy_fields()
		self.validate_added_rows()
		self.validate_rows()
		self.validate_has_editor()
		self.derive_legacy_fields()

	@staticmethod
	def rows(doc) -> list[tuple[str, str]]:
		return [(row.member, row.role) for row in doc.get("people") or []] if doc else []

	def members(self, role: str) -> list[str]:
		return [member for member, row_role in self.rows(self.doc) if row_role == role]

	def adopt_legacy_fields(self):
		"""A writer that only sets the old instructors field (an import, a test) still lands in People."""
		instructors = [row.instructor for row in self.doc.get("instructors") or [] if row.instructor]
		stored_instructors = [row.instructor for row in self.stored.get("instructors")] if self.stored else []
		if instructors not in (stored_instructors, self.members(EDITOR)):
			self.replace_members(EDITOR, instructors)

	def add_course_graders(self):
		"""A course added to a batch brings its Graders along. Only when it is added, so the
		batch can remove them."""
		if self.doc.doctype != "LMS Batch":
			return
		stored = {row.course for row in self.stored.get("courses")} if self.stored else set()
		for row in self.doc.get("courses") or []:
			if row.course in stored:
				continue
			for grader in get_graders(row.course):
				if can_grade(grader) and grader not in self.members(GRADER):
					self.doc.append("people", {"member": grader, "role": GRADER})

	def replace_members(self, role: str, members: list[str]):
		rows = {other: self.members(other) for other in ROLES_BY_DOCTYPE[self.doc.doctype]}
		rows[role] = members
		self.doc.set("people", [{"member": m, "role": r} for r, ms in rows.items() for m in ms])

	def validate_rows(self):
		seen = set()
		for member, role in self.rows(self.doc):
			if role not in ROLES_BY_DOCTYPE[self.doc.doctype]:
				frappe.throw(_("{0} is not a role on a {1}.").format(role, _(self.doc.doctype)))
			if (member, role) in seen:
				frappe.throw(
					_("{0} is already listed as {1}.").format(frappe.bold(member_name(member)), _(role))
				)
			seen.add((member, role))

	def validate_has_editor(self):
		"""Replaces the hidden instructors field's `reqd`, so the message names People."""
		if not self.doc.flags.ignore_mandatory and not self.members(EDITOR):
			frappe.throw(_("Add at least one Editor in People."), frappe.MandatoryError)

	def validate_added_rows(self):
		for member, role in set(self.rows(self.doc)) - set(self.rows(self.stored)):
			if not is_eligible(member, role, self.doc.doctype):
				frappe.throw(eligibility_message(member, role, self.doc.doctype), title=_("Not allowed"))

	def derive_legacy_fields(self):
		self.doc.set("instructors", [{"instructor": editor} for editor in self.members(EDITOR)])


def member_name(user: str) -> str:
	return frappe.db.get_value("User", user, "full_name") or user


def eligibility_message(user: str, role: str, doctype: str) -> str:
	name = frappe.bold(member_name(user))
	if role == GRADER:
		return _("{0} can't grade: only users with the Evaluator role can.").format(name)
	if role == EDITOR:
		return _("{0} can't be an editor: they need the Instructor role.").format(name)
	return _("{0} can't run live classes: they need the Instructor role.").format(name)


@frappe.whitelist(methods=["POST"])
def change_owner(doctype: str, name: str, owner: str):
	"""Hands a course or batch to another LMS Instructor."""
	from lms.lms.access.authored import owns

	if doctype not in ROLES_BY_DOCTYPE or not frappe.db.exists(doctype, name):
		frappe.throw(_("Not found."), frappe.DoesNotExistError)
	if not owns(doctype, name):
		frappe.throw(_("Only the owner or a Moderator can change the owner."), frappe.PermissionError)
	if not frappe.db.exists("User", {"name": owner, "enabled": 1}) or not can_own(doctype, owner):
		frappe.throw(owner_message(doctype))
	frappe.db.set_value(doctype, name, "owner", owner)
	return owner


@frappe.whitelist(methods=["GET", "POST"])
def get_people_details(users: str | list, doctype: str) -> list[dict]:
	"""Name, avatar and the People roles each user may hold on `doctype`, for the People settings."""
	frappe.only_for([*STAFF_SITE_ROLES, *ADMIN_SITE_ROLES])
	if doctype not in ROLES_BY_DOCTYPE:
		frappe.throw(_("Invalid doctype."))
	users = [user for user in frappe.parse_json(users) or [] if isinstance(user, str)][:100]
	if not users:
		return []
	details = frappe.get_all(
		"User", filters={"name": ("in", users)}, fields=["name", "full_name", "username", "user_image"]
	)
	for user in details:
		user.eligible_roles = [
			role for role in ROLES_BY_DOCTYPE[doctype] if is_eligible(user.name, role, doctype)
		]
	return details


def get_eligible_site_roles(doctype: str, role: str | None = None) -> set[str]:
	"""The site roles that may hold `role` on `doctype`: a People role, "owner", or
	any People role when blank."""
	if doctype not in ROLES_BY_DOCTYPE:
		frappe.throw(_("Invalid doctype."))
	if role == "owner":
		return ADMIN_SITE_ROLES | {OWNER_SITE_ROLE[doctype]}
	roles = ROLES_BY_DOCTYPE[doctype] if role is None else (role,)
	if not set(roles) <= set(ROLES_BY_DOCTYPE[doctype]):
		frappe.throw(_("Invalid role."))
	return set().union(*(role_site_roles(doctype, each) for each in roles))


@frappe.whitelist(methods=["GET", "POST"])
def search_people(
	doctype: str,
	role: str | None = None,
	txt: str = "",
	start: int = 0,
	page_len: int = 20,
	names: str | list | None = None,
) -> list[dict]:
	"""Enabled users the People pickers offer for `role` on `doctype`, matched on full name
	or username. Email only for Moderators (lms.lms.learner_access). `names` looks those
	users up instead of matching `txt`."""
	frappe.only_for([*STAFF_SITE_ROLES, *ADMIN_SITE_ROLES])
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))
	filters = [
		["Has Role", "role", "in", get_eligible_site_roles(doctype, role)],
		["enabled", "=", 1],
		["name", "not in", ("Administrator", "Guest")],
	]
	or_filters = [["full_name", "like", f"%{txt}%"], ["username", "like", f"%{txt}%"]]
	if names:
		names = [name for name in frappe.parse_json(names) if isinstance(name, str)]
		filters.append(["name", "in", names or [""]])
		or_filters, start, page_len = None, 0, len(names)
	return frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["name", "full_name", "username", "user_image", *(["email"] if Member().is_moderator else [])],
		distinct=True,
		order_by="full_name asc",
		limit_start=cint(start),
		limit=min(cint(page_len), 20),
	)


def add_missing_rows(doctype: str, name: str, rows: list[tuple[str, str]]):
	"""Writes People rows straight to the table, skipping ones already there, for a
	patch that must not re-run the parent's validation."""
	present = {
		(row.member, row.role)
		for row in frappe.get_all(
			"LMS Role Assignment",
			filters={"parent": name, "parenttype": doctype, "parentfield": "people"},
			fields=["member", "role"],
		)
	}
	idx = len(present)
	for member, role in dict.fromkeys(rows):
		if (member, role) in present or not frappe.db.exists("User", member):
			continue
		idx += 1
		frappe.get_doc(
			{
				"doctype": "LMS Role Assignment",
				"parent": name,
				"parenttype": doctype,
				"parentfield": "people",
				"idx": idx,
				"member": member,
				"role": role,
			}
		).db_insert()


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
