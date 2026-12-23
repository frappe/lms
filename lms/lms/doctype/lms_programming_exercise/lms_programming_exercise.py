# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cstr

from lms.lms.access.assessment import assessment_has_permission
from lms.lms.access.assessment_lists import assessment_query_conditions
from lms.lms.access.sharing import SharedWithStaffOnly
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.lessons.assessments import RenamableAssessment
from lms.lms.utils import generate_slug


class LMSProgrammingExercise(RenamableAssessment, SharedWithStaffOnly, AuthoredDocument, Document):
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
			if not self.title:
				frappe.throw(_("Title is required."), frappe.MandatoryError)
			self.name = generate_slug(
				cstr(self.title), "LMS Programming Exercise", reserved=frozenset({"new"})
			)

	def on_trash(self) -> None:
		# The exercise's authors may clear every learner's row under it.
		for submission in frappe.get_all(
			"LMS Programming Exercise Submission", {"exercise": self.name}, pluck="name"
		):
			# nosemgrep: lms-unjustified-ignore-permissions - the exercise delete was authorised; its submissions go with it
			frappe.delete_doc("LMS Programming Exercise Submission", submission, ignore_permissions=True)

	def validate(self) -> None:
		self.validate_test_cases()

	def validate_test_cases(self) -> None:
		if not self.test_cases:
			frappe.throw(_("At least one test case is required for the programming exercise."))


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return assessment_query_conditions("LMS Programming Exercise", user)
