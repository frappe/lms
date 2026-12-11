import frappe


def execute() -> None:
	"""Only Moderators award badges by hand, as only they edit LMS Badge. Take the
	LMS Instructor and LMS Evaluator rows out of customised permission sets too."""
	frappe.db.delete(
		"Custom DocPerm",
		{"parent": "LMS Badge Assignment", "role": ("in", ["LMS Instructor", "LMS Evaluator"])},
	)
	frappe.clear_cache(doctype="LMS Badge Assignment")
