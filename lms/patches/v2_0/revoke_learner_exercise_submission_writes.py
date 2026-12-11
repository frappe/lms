import frappe


def execute() -> None:
	"""Programming exercise submissions are written only by the endpoint that runs the
	code, and created directly only by site administrators and Moderators. Take the
	create and write a customised permission set still carries for anyone else."""
	rows = frappe.get_all(
		"Custom DocPerm",
		{
			"parent": "LMS Programming Exercise Submission",
			"permlevel": 0,
			"role": ["in", ("LMS Student", "LMS Instructor", "LMS Evaluator")],
		},
		["name", "role"],
	)
	for row in rows:
		revoked = {"create": 0} if row.role != "LMS Student" else {"create": 0, "write": 0}
		frappe.db.set_value("Custom DocPerm", row.name, revoked)
	if rows:
		frappe.clear_cache(doctype="LMS Programming Exercise Submission")
