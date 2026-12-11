import frappe


def execute() -> None:
	frappe.db.delete("Web Form", "lesson")
	frappe.db.delete("Web Form", "chapter")
	frappe.db.delete("Web Form", "course")
