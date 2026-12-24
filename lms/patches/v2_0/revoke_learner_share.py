import frappe
from frappe.modules.utils import get_module_list


def execute() -> None:
	"""A share grants read, and `email` with it, past every permission hook, so learners
	no longer hold `share` on any LMS DocType. Take it from customised permission sets too."""
	doctypes = frappe.get_all("DocType", {"module": ("in", get_module_list("lms"))}, pluck="name")
	rows = frappe.get_all(
		"Custom DocPerm",
		{"parent": ("in", doctypes), "role": "LMS Student", "share": 1},
		["name", "parent"],
	)
	for row in rows:
		frappe.db.set_value("Custom DocPerm", row.name, "share", 0)
	for doctype in {row.parent for row in rows}:
		frappe.clear_cache(doctype=doctype)
