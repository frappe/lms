import frappe


def execute() -> None:
	frappe.db.delete("Web Form", {"module": "LMS", "is_standard": 1})
