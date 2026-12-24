import frappe


def execute() -> None:
	frappe.db.delete("Page", "lms-home")
