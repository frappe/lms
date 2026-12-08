# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from lms.lms.access.assessment import assessment_has_permission, assessment_query_conditions
from lms.lms.access.sharing import ShareableAssessment
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.lesson_assessments import RenamableAssessment
from lms.lms.schedule_utils import validate_schedule_fields
from lms.lms.utils import generate_slug


class LMSAssignment(RenamableAssessment, ShareableAssessment, AuthoredDocument, Document):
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

	def autoname(self):
		# Insert only, so ASG-##### names and live URLs survive a retitle. "new" is
		# the form's create route, so a title slugging to it takes "new-2".
		if not self.name:
			self.name = generate_slug(self.title, "LMS Assignment", reserved=frozenset({"new"}))

	def validate(self):
		validate_schedule_fields(self)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return assessment_query_conditions("LMS Assignment", user)
