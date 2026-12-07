# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from lms.lms.access.submission import (
	_assessment_submission_query_conditions,
	assessment_submission_has_permission,
	set_submission_scope,
)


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


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_submission_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return _assessment_submission_query_conditions("LMS Programming Exercise Submission", user)
