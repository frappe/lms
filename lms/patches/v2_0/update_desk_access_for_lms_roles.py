import frappe


def execute() -> None:
	roles = ["LMS Instructor", "Moderator", "LMS Evaluator", "LMS Student"]

	for role in roles:
		if frappe.db.exists("Role", role):
			frappe.db.set_value("Role", role, "desk_access", 0)
