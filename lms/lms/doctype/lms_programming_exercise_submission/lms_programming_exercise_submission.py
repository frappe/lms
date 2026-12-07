# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.authored import is_site_administrator
from lms.lms.access.submission import (
	_assessment_submission_query_conditions,
	assessment_submission_has_permission,
	can_review_submission,
)
from lms.lms.roles import Member


class LMSProgrammingExerciseSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_test_case_submission.lms_test_case_submission import LMSTestCaseSubmission

		code: DF.Code
		exercise: DF.Link
		exercise_title: DF.Data | None
		full_code: DF.Check
		member: DF.Link
		member_image: DF.Attach | None
		member_name: DF.Data | None
		status: DF.Literal["", "Passed", "Failed"]
		test_cases: DF.Table[LMSTestCaseSubmission]
	# end: auto-generated types

	def validate(self):
		self.validate_grading_source()

	def validate_grading_source(self):
		"""A learner's row is written only by create_programming_exercise_submission,
		which runs the code on the server; staff who review the row may still edit it."""
		if self.flags.graded_on_server:
			return
		user = frappe.session.user
		if self.is_new():
			allowed = is_site_administrator(user) or Member(user).is_moderator
		else:
			allowed = can_review_submission("LMS Programming Exercise", self.exercise, self.member, user=user)
		if not allowed:
			frappe.throw(
				_("Save your code from the exercise page, which runs it and records the result."),
				frappe.PermissionError,
				title=_("Submission not saved"),
			)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_submission_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return _assessment_submission_query_conditions("LMS Programming Exercise Submission", user)
