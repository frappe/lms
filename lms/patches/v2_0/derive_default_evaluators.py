import frappe

from lms.lms.people import set_default_evaluator


def execute():
	"""The default evaluator is now the first eligible Grader in People. Set it on records
	not saved since, so bookings follow the People order Desk and the LMS show."""
	for course in frappe.get_all("LMS Course", fields=["name", "evaluation"]):
		if not set_default_evaluator("LMS Course", course.name) and course.evaluation:
			print(f"LMS Course {course.name} has evaluation on but no eligible Grader in People.")

	for batch in frappe.get_all("LMS Batch", fields=["name", "evaluation"]):
		if not set_default_evaluator("LMS Batch", batch.name) and batch.evaluation:
			print(f"LMS Batch {batch.name} has evaluation on but no eligible Grader in People.")
