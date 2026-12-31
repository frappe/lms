import frappe


def execute():
	"""Course Creators and Batch Evaluators pick an evaluator through select; schedules are for
	the evaluator and Moderators. Take read back on sites with their own permission rows too."""
	rows = frappe.get_all(
		"Custom DocPerm",
		{
			"parent": "Course Evaluator",
			"permlevel": 0,
			"role": ["in", ("Course Creator", "Batch Evaluator")],
			"read": 1,
		},
		pluck="name",
	)
	revoked = dict.fromkeys(("read", "report", "export", "print", "email", "share"), 0)
	for name in rows:
		frappe.db.set_value("Custom DocPerm", name, {**revoked, "select": 1})
	if rows:
		frappe.clear_cache(doctype="Course Evaluator")
