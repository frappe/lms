# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.submission import (
	assessment_submission_has_permission,
	set_submission_scope,
	submission_query_conditions,
)
from lms.lms.learner_access import can_read

LIST_FIELDS = ("name", "exercise", "exercise_title", "member_name", "member_image", "status", "modified")


class LMSProgrammingExerciseSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_test_case_submission.lms_test_case_submission import LMSTestCaseSubmission

		batch: DF.Link | None
		code: DF.Code
		course: DF.Link | None
		exercise: DF.Link
		exercise_title: DF.Data | None
		full_code: DF.Check
		member: DF.Link
		member_image: DF.Attach | None
		member_name: DF.Data | None
		status: DF.Literal["", "Passed", "Failed"]
		test_cases: DF.Table[LMSTestCaseSubmission]
	# end: auto-generated types

	def before_insert(self):
		set_submission_scope(self)


# v17: learners may read their submissions through REST again once user IDs are not emails.
@frappe.whitelist(methods=["GET", "POST"])
def get_submission(name: str) -> dict:
	"""A submission the caller may read: their own, or one they review."""
	if not can_read("LMS Programming Exercise Submission", name):
		frappe.throw(_("You cannot read this submission."), frappe.PermissionError)
	doc = frappe.get_doc("LMS Programming Exercise Submission", name)
	return {
		**{
			field: doc.get(field)
			for field in ("name", "exercise", "member", "member_name", "status", "code", "full_code")
		},
		"test_cases": [
			{field: row.get(field) for field in ("input", "output", "expected_output", "status")}
			for row in doc.test_cases
		],
	}


@frappe.whitelist(methods=["GET", "POST"])
def get_own_submission(exercise: str) -> str | None:
	"""The name of the caller's submission to `exercise`."""
	return frappe.db.get_value(
		"LMS Programming Exercise Submission", {"exercise": exercise, "member": frappe.session.user}
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_own_submissions(
	filters: dict | None = None, limit_start: int = 0, limit_page_length: int = 24
) -> list[dict]:
	"""A page of the caller's submissions, newest first, filtered by exercise or status."""
	return frappe.get_all(
		"LMS Programming Exercise Submission",
		own_filters(filters),
		LIST_FIELDS,
		order_by="modified desc",
		start=limit_start,
		page_length=limit_page_length,
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_own_submission_count(filters: dict | None = None) -> int:
	"""The count get_own_submissions pages through."""
	return frappe.db.count("LMS Programming Exercise Submission", own_filters(filters))


def own_filters(filters: dict | None) -> dict:
	"""`filters` narrowed to the exercise and status keys, on the caller's own rows."""
	filters = {key: value for key, value in (filters or {}).items() if key in ("exercise", "status")}
	return {**filters, "member": frappe.session.user}


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_submission_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return submission_query_conditions("LMS Programming Exercise Submission", user)
