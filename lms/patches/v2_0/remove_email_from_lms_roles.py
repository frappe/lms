import frappe

from lms.lms.roles import LMS_ROLES


def execute() -> None:
	"""Take `email` off customised DocPerms of LMS roles on LMS DocTypes.

	Learners become System Users, and for System Users frappe's email.make sends
	to any recipient once they hold `email` on the record. The standard DocPerms
	lost it in the DocType JSON; this covers sites that customised them."""
	doctypes = frappe.get_all("DocType", {"module": ("in", ["LMS", "Job"])}, pluck="name")
	rows = frappe.get_all(
		"Custom DocPerm",
		{"parent": ("in", doctypes), "role": ("in", list(LMS_ROLES)), "email": 1},
		pluck="name",
	)
	for name in rows:
		frappe.db.set_value("Custom DocPerm", name, "email", 0)
	if rows:
		frappe.clear_cache()
