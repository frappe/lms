import frappe


def execute() -> None:
	"""A certificate names who passed the learner: the evaluator of its passed evaluation.
	Certificates without one keep their evaluator, which was the course's default."""
	passed = frappe.get_all(
		"LMS Certificate Evaluation",
		filters={"status": "Pass", "evaluator": ("is", "set")},
		fields=["member", "course", "batch_name", "evaluator", "evaluator_name"],
		# The latest pass is written last, so it wins.
		order_by="creation asc",
	)
	for evaluation in passed:
		frappe.db.set_value(
			"LMS Certificate",
			{
				"member": evaluation.member,
				"course": evaluation.course,
				"batch_name": evaluation.batch_name or ("is", "not set"),
			},
			{"evaluator": evaluation.evaluator, "evaluator_name": evaluation.evaluator_name},
			update_modified=False,
		)
