import frappe


def execute():
	"""Only Moderators award badges by hand, as only they edit LMS Badge. Take the
	Course Creator and Batch Evaluator rows out of customised permission sets too."""
	frappe.db.delete(
		"Custom DocPerm",
		{"parent": "LMS Badge Assignment", "role": ("in", ["Course Creator", "Batch Evaluator"])},
	)
	frappe.clear_cache(doctype="LMS Badge Assignment")
