# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class LMSLessonAssessment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		assessment_name: DF.DynamicLink
		assessment_type: DF.Link
		instructor_only: DF.Check
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types

	# Derived rows, rebuilt from the lesson's own content on every save. Child doctypes
	# fire no doc_events, so the rebuild lives on Course Lesson, the document that saves.
	pass
