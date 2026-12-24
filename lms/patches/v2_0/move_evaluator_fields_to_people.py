import frappe

from lms.lms.people import GRADER, add_missing_rows


def execute() -> None:
	"""Each LMS Course.evaluator and Batch Course.evaluator becomes a Grader row in People, if it
	is not one already. Frappe keeps the dropped columns, so they are read with SQL. As in
	move_instructors_and_evaluators_to_people, a course's evaluator only graded its paid
	certificate, so only then does it become a Grader."""
	if frappe.db.has_column("LMS Course", "evaluator"):
		for course, evaluator, paid_certificate in frappe.db.sql(
			"select name, evaluator, paid_certificate from `tabLMS Course` where coalesce(evaluator, '') != ''"
		):
			if paid_certificate:
				add_missing_rows("LMS Course", course, [(evaluator, GRADER)])
	if frappe.db.has_column("Batch Course", "evaluator"):
		for batch, evaluator in frappe.db.sql(
			"""select parent, evaluator from `tabBatch Course`
			where parenttype = 'LMS Batch' and coalesce(evaluator, '') != ''"""
		):
			add_missing_rows("LMS Batch", batch, [(evaluator, GRADER)])
