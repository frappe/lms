import frappe
from frappe import _

from lms.lms.access.batch import can_author_batch
from lms.lms.utils import get_assignment_details, get_exercise_details, get_quiz_details


@frappe.whitelist(methods=["GET"])
def get_assessments(batch: str) -> list[dict]:
	"""A batch's assessments with the caller's own submission status, for its learners and staff."""
	member = frappe.session.user
	is_enrolled = frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member})
	if not is_enrolled and not can_author_batch(batch, user=member):
		frappe.throw(
			_("You are not authorized to view the assessments of this batch."), frappe.PermissionError
		)

	assessments = frappe.get_all(
		"LMS Assessment",
		{"parent": batch},
		["name", "assessment_type", "assessment_name"],
		order_by="idx",
	)

	for assessment in assessments:
		if assessment.assessment_type == "LMS Assignment":
			assessment = get_assignment_details(assessment, member)

		elif assessment.assessment_type == "LMS Quiz":
			assessment = get_quiz_details(assessment, member)

		elif assessment.assessment_type == "LMS Programming Exercise":
			assessment = get_exercise_details(assessment, member)

	return assessments


@frappe.whitelist(methods=["POST"])
def remove_batch_assessments(batch: str, assessments: list):
	"""Drop assessment rows through the batch's own save, so its permissions and validate decide."""
	doc = frappe.get_doc("LMS Batch", batch)
	doc.set("assessment", [row for row in doc.assessment if row.name not in assessments])
	doc.save()
