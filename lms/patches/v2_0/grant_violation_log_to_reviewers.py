import frappe

from lms.lms.roles import Role
from lms.patches.v2_0.reconcile_custom_docperm_permlevels import add_missing_custom_docperm

DOCTYPE = "LMS Quiz Violation Log"


def execute() -> None:
	"""Quiz reviewers read violation logs and their frames; the non-LMS Instructor role
	reads none. Carry both into customised permission sets."""
	if not frappe.db.exists("Custom DocPerm", {"parent": DOCTYPE}):
		return
	frappe.db.delete("Custom DocPerm", {"parent": DOCTYPE, "role": "Instructor"})
	for role in (Role.INSTRUCTOR, Role.EVALUATOR, Role.MODERATOR):
		add_missing_custom_docperm(DOCTYPE, role, 0)
	frappe.clear_cache(doctype=DOCTYPE)
