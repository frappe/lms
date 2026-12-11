import frappe


def execute() -> None:
	"""A paid certificate was always an evaluated one, and the certificate switch now covers it.
	A paid course includes its certificate, so one also marked as selling it keeps only the evaluation."""
	frappe.db.set_value(
		"LMS Course",
		{"paid_certificate": 1},
		{"enable_certification": 1, "evaluation": 1},
		update_modified=False,
	)
	frappe.db.set_value(
		"LMS Course", {"paid_certificate": 1, "paid_course": 1}, "paid_certificate", 0, update_modified=False
	)
