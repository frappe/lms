import frappe


def execute() -> None:
	evaluator_users = frappe.get_all("Evaluator Schedule", pluck="evaluator")

	# Add LMS Evaluator role to all Evaluator Schedule users
	for user in evaluator_users:
		if not frappe.db.exists("Has Role", {"parent": user, "role": "LMS Evaluator"}):
			doc = frappe.new_doc("Has Role")
			doc.parent = user
			doc.parenttype = "User"
			doc.parentfield = "roles"
			doc.role = "LMS Evaluator"
			# nosemgrep: lms-unjustified-ignore-permissions - patch, runs as Administrator
			doc.save(ignore_permissions=True)

	# Remove LMS Evaluator role from users who are not in Evaluator Schedule
	stale_users = frappe.get_all(
		"Has Role",
		filters={
			"role": "LMS Evaluator",
			"parent": ["not in", evaluator_users or [""]],
			"parenttype": "User",
		},
		pluck="parent",
	)
	for user in stale_users:
		frappe.db.delete("Has Role", {"parent": user, "role": "LMS Evaluator"})

	for user in set(evaluator_users + stale_users):
		frappe.clear_cache(user=user)
