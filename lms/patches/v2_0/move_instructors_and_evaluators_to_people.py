import frappe

from lms.lms.people import EDITOR, GRADER, add_missing_rows


def execute() -> None:
	"""Instructors become Editors and evaluators Graders. The old fields keep their
	data; LMS Course and LMS Batch derive them from People on save. A course's evaluator
	only graded its paid certificate, so only then does it become a Grader."""
	for course in frappe.get_all("LMS Course", fields=["name", "evaluator", "paid_certificate"]):
		graded = course.evaluator and course.paid_certificate
		add_people("LMS Course", course.name, [course.evaluator] if graded else [])

	for batch in frappe.get_all("LMS Batch", pluck="name"):
		graders = frappe.get_all(
			"Batch Course",
			filters={"parent": batch, "parenttype": "LMS Batch", "evaluator": ("is", "set")},
			pluck="evaluator",
			order_by="idx asc",
		)
		add_people("LMS Batch", batch, graders)


def add_people(doctype: str, name: str, graders: list[str]) -> None:
	editors = frappe.get_all(
		"Course Instructor",
		filters={"parent": name, "parenttype": doctype, "instructor": ("is", "set")},
		pluck="instructor",
		order_by="idx asc",
	)
	add_missing_rows(doctype, name, [(editor, EDITOR) for editor in editors] + [(g, GRADER) for g in graders])
