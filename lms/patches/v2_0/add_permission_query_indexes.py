import frappe


def execute() -> None:
	"""Index what the list conditions filter on: a Batch's owner is scanned by every list of
	batch-scoped records, and an Evaluation's evaluator is half of its own list condition."""
	frappe.db.add_index("LMS Batch", ["owner"])
	frappe.db.add_index("LMS Certificate Evaluation", ["evaluator"])
