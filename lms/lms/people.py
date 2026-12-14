# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt


from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.request_memo import memoize_for_request
from lms.lms.roles import Role

if TYPE_CHECKING:
	from lms.lms.doctype.lms_batch.lms_batch import LMSBatch
	from lms.lms.doctype.lms_course.lms_course import LMSCourse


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
	user = user or frappe.session.user
	# A disabled user keeps their roles.
	return GRADER_SITE_ROLE in frappe.get_roles(user) and bool(frappe.db.get_value("User", user, "enabled"))


def owner_message(doctype: str) -> str:
	if doctype == "LMS Batch":
		return _("Only an Instructor or a Moderator can own a batch.")
	return _("Only an Instructor or a Moderator can own a course.")


@memoize_for_request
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


def get_first_active_graders(courses: list[str]) -> dict[str, str]:
	"""The first of get_active_graders for each of `courses` that has one, in one query."""
	if not courses:
		return {}
	rows = frappe.get_all(
		"LMS Role Assignment",
		filters={
			"parenttype": "LMS Course",
			"parent": ["in", courses],
			"parentfield": "people",
			"role": GRADER,
		},
		fields=["parent", "member"],
		order_by="idx asc",
	)
	active = {member for member in {row.member for row in rows} if can_grade(member)}
	first: dict[str, str] = {}
	for row in rows:
		if row.member in active:
			first.setdefault(row.parent, row.member)
	return first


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

	def __init__(self, doc: Document) -> None:
		self.doc = doc
		self.stored = None if doc.is_new() else doc.get_doc_before_save()

	def sync(self) -> None:
		self.adopt_legacy_fields()
		self.add_course_graders()
		self.validate_added_rows()
		self.validate_rows()
		self.validate_has_editor()
		self.derive_legacy_fields()

	@staticmethod
	def rows(doc: Document | None) -> list[tuple[str, str]]:
		return [(row.member, row.role) for row in doc.get("people") or []] if doc else []

	def members(self, role: str) -> list[str]:
		return [member for member, row_role in self.rows(self.doc) if row_role == role]

	def adopt_legacy_fields(self) -> None:
		"""A writer that only sets the old instructors field (an import, a test) still lands in People."""
		instructors = [row.instructor for row in self.doc.get("instructors") or [] if row.instructor]
		stored_instructors = [row.instructor for row in self.stored.get("instructors")] if self.stored else []
		if instructors not in (stored_instructors, self.members(EDITOR)):
			self.replace_members(EDITOR, instructors)

	def add_course_graders(self) -> None:
		"""A course added to a batch brings its Graders along. Only when it is added, so the
		batch can remove them."""
		if self.doc.doctype != "LMS Batch":
			return
		stored = {row.course for row in self.stored.get("courses")} if self.stored else set()
		for row in self.doc.get("courses") or []:
			if row.course in stored:
				continue
			for grader in get_active_graders(row.course):
				if grader not in self.members(GRADER):
					self.doc.append("people", {"member": grader, "role": GRADER})

	def replace_members(self, role: str, members: list[str]) -> None:
		rows = {other: self.members(other) for other in ROLES_BY_DOCTYPE[self.doc.doctype]}
		rows[role] = members
		self.doc.set("people", [{"member": m, "role": r} for r, ms in rows.items() for m in ms])

	def validate_rows(self) -> None:
		seen = set()
		for member, role in self.rows(self.doc):
			if role not in ROLES_BY_DOCTYPE[self.doc.doctype]:
				frappe.throw(_("{0} is not a role on a {1}.").format(role, _(self.doc.doctype)))
			if (member, role) in seen:
				frappe.throw(
					_("{0} is already listed as {1}.").format(frappe.bold(member_name(member)), _(role))
				)
			seen.add((member, role))

	def validate_has_editor(self) -> None:
		"""Replaces the hidden instructors field's `reqd`, so the message names People."""
		if not self.doc.flags.ignore_mandatory and not self.members(EDITOR):
			frappe.throw(_("Add at least one Editor in People."), frappe.MandatoryError)

	def validate_added_rows(self) -> None:
		for member, role in set(self.rows(self.doc)) - set(self.rows(self.stored)):
			if not is_eligible(member, role, self.doc.doctype):
				frappe.throw(eligibility_message(member, role, self.doc.doctype), title=_("Not allowed"))

	def derive_legacy_fields(self) -> None:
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


def add_missing_rows(doctype: str, name: str, rows: list[tuple[str, str]]) -> None:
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
