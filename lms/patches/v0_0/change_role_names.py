import frappe


def execute() -> None:
	if frappe.db.exists("Role", "Course Instructor"):
		frappe.rename_doc("Role", "Course Instructor", "Instructor")

	if frappe.db.exists("Role", "Course Moderator"):
		frappe.rename_doc("Role", "Course Moderator", "Moderator")
