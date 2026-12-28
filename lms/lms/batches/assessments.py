from typing import TYPE_CHECKING

import frappe
from frappe import _

from lms.lms.access.batch import can_change_batch_assessments, is_batch_staff
from lms.lms.learner_methods import allow_learners
from lms.lms.utils import get_lms_route

if TYPE_CHECKING:
	from lms.lms.doctype.lms_batch.lms_batch import LMSBatch


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_assessments(batch: str) -> list[dict]:
	"""A batch's assessments with the caller's own submission status, for its learners and staff."""
	member = frappe.session.user
	is_enrolled = frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member})
	if not is_enrolled and not is_batch_staff(batch, user=member):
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
def add_batch_assessments(batch: str, assessments: list[dict]) -> None:
	"""Append `{assessment_type, assessment_name}` rows to a batch's assessments. The batch's
	own validate still limits them to assessments the caller may administer."""
	doc = _get_batch_for_assessment_change(batch)
	for assessment in assessments:
		if not (assessment.get("assessment_type") and assessment.get("assessment_name")):
			frappe.throw(_("Each assessment needs a type and name."))
		doc.append(
			"assessment",
			{
				"assessment_type": assessment["assessment_type"],
				"assessment_name": assessment["assessment_name"],
			},
		)
	doc.save()


@frappe.whitelist(methods=["POST"])
def remove_batch_assessments(batch: str, assessments: list) -> None:
	"""Drop assessment rows through the batch's own save, so its validate decides."""
	doc = _get_batch_for_assessment_change(batch)
	for row in [row for row in doc.assessment if row.name in assessments]:
		doc.remove(row)
	doc.save()


def _get_batch_for_assessment_change(batch: str) -> "LMSBatch":
	"""The batch, saved without the write check for a Grader, who may change this table only."""
	if not can_change_batch_assessments(batch):
		frappe.throw(
			_("You are not authorized to change the assessments of this batch."), frappe.PermissionError
		)
	doc = frappe.get_doc("LMS Batch", batch)
	# nosemgrep: lms-unjustified-ignore-permissions - can_change_batch_assessments checked above; the method touches only the assessment rows
	doc.flags.ignore_permissions = True
	return doc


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
