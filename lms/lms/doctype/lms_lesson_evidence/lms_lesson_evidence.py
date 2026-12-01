# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class LMSLessonEvidence(Document):
	pass


def on_doctype_update():
	# One result per learner and lesson; the learner's streak and lessons look rows up by member.
	frappe.db.add_unique("LMS Lesson Evidence", ["enrollment", "lesson"], constraint_name="enrollment_lesson")
	frappe.db.add_index("LMS Lesson Evidence", ["member", "lesson"])
