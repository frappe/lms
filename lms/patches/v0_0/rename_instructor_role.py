import frappe


def execute() -> None:
	frappe.rename_doc("Role", "Instructor", "Course Creator")
