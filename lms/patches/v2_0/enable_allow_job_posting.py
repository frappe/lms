import frappe


def execute() -> None:
	frappe.db.set_single_value("LMS Settings", "allow_job_posting", 1)
