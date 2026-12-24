import frappe


def execute() -> None:
	frappe.db.set_single_value("LMS Settings", "programming_exercises", True)
