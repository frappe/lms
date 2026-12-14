# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class LMSLessonEvidence(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		course: DF.Link
		criteria: DF.JSON | None
		enrollment: DF.Link
		feedback: DF.Text | None
		flow_session: DF.Link | None
		idea_state: DF.JSON | None
		kind: DF.Data | None
		lesson: DF.Link
		member: DF.Link
		passed: DF.Check
		response: DF.JSON | None
		score: DF.Percent
		status: DF.Literal["Recorded", "Grading", "Graded"]
	# end: auto-generated types


def on_doctype_update() -> None:
	# One result per learner and lesson; the learner's streak and lessons look rows up by member.
	frappe.db.add_unique("LMS Lesson Evidence", ["enrollment", "lesson"], constraint_name="enrollment_lesson")
	frappe.db.add_index("LMS Lesson Evidence", ["member", "lesson"])
