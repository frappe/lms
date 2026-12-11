# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.assessment import assessment_has_permission
from lms.lms.access.assessment_lists import assessment_query_conditions
from lms.lms.access.sharing import ShareableAssessment
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.lessons.assessments import RenamableAssessment
from lms.lms.utils import generate_slug


class LMSProgrammingExercise(RenamableAssessment, ShareableAssessment, AuthoredDocument, Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_content_author.lms_content_author import LMSContentAuthor
		from lms.lms.doctype.lms_test_case.lms_test_case import LMSTestCase

		authors: DF.TableMultiSelect[LMSContentAuthor]
		general_access: DF.Literal["Restricted", "All staff"]
		language: DF.Literal["Python", "JavaScript", "Rust", "Go"]
		problem_statement: DF.TextEditor
		starter_code: DF.Code | None
		test_cases: DF.Table[LMSTestCase]
		title: DF.Data
	# end: auto-generated types

	def autoname(self) -> None:
		# See LMSAssignment.autoname. Older exercises keep their hash names.
		if not self.name:
			self.name = generate_slug(self.title, "LMS Programming Exercise", reserved=frozenset({"new"}))

	def validate(self) -> None:
		self.validate_test_cases()

	def validate_test_cases(self) -> None:
		if not self.test_cases:
			frappe.throw(_("At least one test case is required for the programming exercise."))


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return assessment_query_conditions("LMS Programming Exercise", user)


@frappe.whitelist(methods=["POST"])
def delete_programming_exercise(exercise: str) -> None:
	"""Delete an exercise and every submission to it, for those who may delete the exercise."""
	frappe.has_permission("LMS Programming Exercise", "delete", doc=exercise, throw=True)
	# The rows link to the exercise, so they go first. The exercise's authors may
	# clear every learner's row under it; the hook on each row agrees.
	submissions = frappe.get_all("LMS Programming Exercise Submission", {"exercise": exercise}, pluck="name")
	for submission in submissions:
		frappe.delete_doc("LMS Programming Exercise Submission", submission)
	frappe.delete_doc("LMS Programming Exercise", exercise)
