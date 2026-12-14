import frappe
from frappe.modules.utils import get_module_list

from lms.lms.roles import STAFF_ROLES, Role


def execute() -> None:
	"""Learners hold no DocPerm on LMS doctypes: they read and write through LMS methods,
	since REST hands any reader `owner` and `modified_by`, which are emails until
	Frappe v17. Take LMS Student out of customised permission sets too.

	Every user holds LMS Student, so staff relied on its row where they had none of their
	own; each removed row is copied to the staff roles LMS now ships a row for and the
	customised set lacks."""
	doctypes = frappe.get_all("DocType", {"module": ("in", get_module_list("lms"))}, pluck="name")
	for name in frappe.get_all(
		"Custom DocPerm", {"parent": ("in", doctypes), "role": Role.STUDENT}, pluck="name"
	):
		row = frappe.get_doc("Custom DocPerm", name)
		shipped = set(
			frappe.get_all(
				"DocPerm",
				{"parent": row.parent, "permlevel": row.permlevel, "role": ("in", STAFF_ROLES)},
				pluck="role",
			)
		)
		customised = set(
			frappe.get_all("Custom DocPerm", {"parent": row.parent, "permlevel": row.permlevel}, pluck="role")
		)
		for role in shipped - customised:
			copy = frappe.copy_doc(row)
			copy.role = role
			# nosemgrep: lms-unjustified-ignore-permissions - patch, runs as Administrator
			copy.insert(ignore_permissions=True)
		# Custom DocPerm's `delete` checkbox shadows Document.delete.
		# nosemgrep: lms-unjustified-ignore-permissions - patch, runs as Administrator
		frappe.delete_doc("Custom DocPerm", row.name, ignore_permissions=True)
		frappe.clear_cache(doctype=row.parent)
