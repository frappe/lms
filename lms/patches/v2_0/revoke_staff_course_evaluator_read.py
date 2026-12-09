import frappe


def execute():
	"""Course Evaluator records are named by user ID, the email on older sites, so only
	Moderators read them. Take the LMS Instructor and LMS Evaluator rows out of
	customised permission sets too."""
	frappe.db.delete(
		"Custom DocPerm",
		{"parent": "Course Evaluator", "role": ("in", ["LMS Instructor", "LMS Evaluator"])},
	)
	frappe.clear_cache(doctype="Course Evaluator")
