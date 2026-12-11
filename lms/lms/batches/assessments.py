import frappe
from frappe import _

from lms.lms.access.batch import can_author_batch
from lms.lms.utils import get_lms_route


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

	assessments = [row for row in assessments if frappe.db.exists(row.assessment_type, row.assessment_name)]
	for assessment in assessments:
		if assessment.assessment_type == "LMS Assignment":
			assessment = get_assignment_details(assessment, member)

		elif assessment.assessment_type == "LMS Quiz":
			assessment = get_quiz_details(assessment, member)

		elif assessment.assessment_type == "LMS Programming Exercise":
			assessment = get_exercise_details(assessment, member)

	return assessments


@frappe.whitelist(methods=["POST"])
def remove_batch_assessments(batch: str, assessments: list) -> None:
	"""Drop assessment rows through the batch's own save, so its permissions and validate decide."""
	doc = frappe.get_doc("LMS Batch", batch)
	doc.set("assessment", [row for row in doc.assessment if row.name not in assessments])
	doc.save()


def get_assignment_details(assessment: dict, member: str) -> dict:
	assessment.title = frappe.db.get_value("LMS Assignment", assessment.assessment_name, "title")

	existing_submission = frappe.db.exists(
		{
			"doctype": "LMS Assignment Submission",
			"member": member,
			"assignment": assessment.assessment_name,
		}
	)
	assessment.completed = False
	if existing_submission:
		assessment.submission = frappe.db.get_value(
			"LMS Assignment Submission",
			existing_submission,
			["name", "status", "comments"],
			as_dict=True,
		)
		assessment.completed = True
		assessment.status = assessment.submission.status
	else:
		assessment.status = "Not Attempted"
		assessment.color = "red"

	assessment.edit_url = f"/assignments/edit/{assessment.assessment_name}"
	submission_name = existing_submission if existing_submission else "new"
	assessment.url = get_lms_route(f"assignment-submission/{assessment.assessment_name}/{submission_name}")

	return assessment


def get_quiz_details(assessment: dict, member: str) -> dict:
	assessment_details = frappe.db.get_value(
		"LMS Quiz", assessment.assessment_name, ["title", "passing_percentage"], as_dict=1
	)
	assessment.title = assessment_details.title

	existing_submission = frappe.get_all(
		"LMS Quiz Submission",
		{
			"member": member,
			"quiz": assessment.assessment_name,
		},
		["name", "score", "percentage"],
		order_by="percentage desc",
	)

	if len(existing_submission):
		assessment.submission = existing_submission[0]
		assessment.completed = True
		assessment.status = assessment.submission.percentage or assessment.submission.score
	else:
		assessment.status = "Not Attempted"
		assessment.color = "red"
		assessment.completed = False

	assessment.edit_url = f"/quizzes/edit/{assessment.assessment_name}"
	if len(existing_submission):
		assessment.url = f"/quiz-submission/{existing_submission[0].name}"
	else:
		assessment.url = f"/quiz/{assessment.assessment_name}"

	return assessment


def get_exercise_details(assessment: dict, member: str) -> dict:
	assessment.title = frappe.db.get_value("LMS Programming Exercise", assessment.assessment_name, "title")
	filters = {"member": member, "exercise": assessment.assessment_name}

	if frappe.db.exists("LMS Programming Exercise Submission", filters):
		assessment.submission = frappe.db.get_value(
			"LMS Programming Exercise Submission",
			filters,
			["name", "status"],
			as_dict=True,
		)
		assessment.completed = True
		assessment.status = assessment.submission.status
		assessment.edit_url = (
			f"/programming-exercise-submission/{assessment.assessment_name}/{assessment.submission.name}"
		)
	else:
		assessment.status = "Not Attempted"
		assessment.color = "red"
		assessment.completed = False
		assessment.edit_url = f"/programming-exercise-submission/{assessment.assessment_name}/new"

	return assessment
