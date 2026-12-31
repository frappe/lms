# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.assessment import (
	assessment_has_permission,
	can_access_assessment,
	can_read_as_staff,
)
from lms.lms.access.assessment_lists import assessment_query_conditions
from lms.lms.access.sharing import SharedWithStaffOnly
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.learner_methods import allow_learners
from lms.lms.lessons.assessments import RenamableAssessment
from lms.lms.schedule_utils import enrich_schedule_payload, validate_schedule_fields
from lms.lms.users.public import without_user_ids
from lms.lms.utils import generate_slug


class LMSAssignment(RenamableAssessment, SharedWithStaffOnly, AuthoredDocument, Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_content_author.lms_content_author import LMSContentAuthor

		answer: DF.TextEditor | None
		authors: DF.TableMultiSelect[LMSContentAuthor]
		course: DF.Link | None
		enable_scheduling: DF.Check
		general_access: DF.Literal["Restricted", "All staff"]
		grade_assignment: DF.Check
		question: DF.TextEditor
		schedule_end: DF.Datetime | None
		schedule_start: DF.Datetime | None
		show_answer: DF.Check
		title: DF.Data
		type: DF.Literal["Document", "PDF", "URL", "Image", "Text", "Audio"]
	# end: auto-generated types

	def autoname(self) -> None:
		# Insert only, so ASG-##### names and live URLs survive a retitle. "new" is
		# the form's create route, so a title slugging to it takes "new-2".
		if not self.name:
			if not self.title:
				frappe.throw(_("Title is required."), frappe.MandatoryError)
			self.name = generate_slug(self.title, "LMS Assignment", reserved=frozenset({"new"}))

	def validate(self) -> None:
		validate_schedule_fields(self)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return assessment_query_conditions("LMS Assignment", user)


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_assignment(name: str) -> dict:
	"""An assignment its reader may open, with field-level read rules and the schedule's block reason."""
	if not isinstance(name, str):
		frappe.throw(_("Assignment must be a string."))

	# A missing name answers as a forbidden one, so names cannot be probed.
	if not frappe.db.exists("LMS Assignment", name) or not can_access_assessment("LMS Assignment", name):
		frappe.throw(_("You cannot read this assignment."), frappe.PermissionError)
	doc = frappe.get_doc("LMS Assignment", name)
	doc.apply_fieldlevel_read_permissions()
	# Staff who are only enrolled read it as learners do.
	if not can_read_as_staff("LMS Assignment", name):
		doc.answer = None
	return without_user_ids(enrich_schedule_payload(doc.as_dict()))
