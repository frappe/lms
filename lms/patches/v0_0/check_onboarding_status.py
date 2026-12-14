import frappe


def execute() -> None:
	if (
		frappe.db.count("LMS Course")
		and frappe.db.count("Course Chapter")
		and frappe.db.count("Course Lesson")
		and frappe.db.count("LMS Quiz")
	):
		frappe.db.set_single_value("LMS Settings", "is_onboarding_complete", True)
