# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Which private files staff may list and download. Frappe looks at the role on the record a file
is attached to, never at the hooks that narrow that role to one's own courses."""

import frappe
from frappe.query_builder import Bracket
from pypika.terms import LiteralValue

from lms.lms.access.batch import taught_by
from lms.lms.access.course import render_condition
from lms.lms.access.lesson import file_has_permission
from lms.lms.access.submission import SUBMISSION_ASSESSMENT_FIELDS, submission_query_conditions
from lms.lms.doctype.lms_quiz_violation_log import lms_quiz_violation_log
from lms.lms.roles import Member


class RestrictedFile:
	"""Extends File: /private/files asks `is_downloadable`, which runs no has_permission hook."""

	def is_downloadable(self) -> bool:
		# The upload's own row too: anyone may add a row that names a file they can read.
		upload = get_upload(self.file_url) if self.is_private else None
		return super().is_downloadable() and all(file_has_permission(row) for row in (self, upload or self))


def get_file_query_conditions(user: str | None = None, **kwargs: object) -> str:
	"""Staff list a private file attached to a lesson, submission or violation log only when it
	is theirs, or the lesson or record is. Frappe already limits a learner to their own files."""
	user = user or frappe.session.user
	member = Member(user)
	if member.is_moderator or not member.is_staff:
		return ""
	file = frappe.qb.DocType("File")
	lesson = frappe.qb.DocType("Course Lesson")
	conditions = {name: submission_query_conditions(name, user) for name in SUBMISSION_ASSESSMENT_FIELDS}
	conditions["LMS Quiz Violation Log"] = lms_quiz_violation_log.get_permission_query_conditions(user)
	conditions["Course Lesson"] = render_condition(lesson.course.isin(taught_by("LMS Course", user)))

	listed = (
		(file.is_private == 0)
		| (file.owner == LiteralValue(frappe.db.escape(user)))
		| file.attached_to_doctype.isnull()
		| file.attached_to_doctype.notin(list(conditions))
	)
	for doctype, condition in conditions.items():
		record = frappe.qb.DocType(doctype)
		readable = frappe.qb.from_(record).select(record.name).where(LiteralValue(condition))
		listed |= (file.attached_to_doctype == doctype) & file.attached_to_name.isin(readable)
	return render_condition(Bracket(listed))
