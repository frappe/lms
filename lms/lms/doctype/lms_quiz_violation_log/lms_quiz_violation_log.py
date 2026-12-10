# Copyright (c) 2026, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from lms.lms.access.assessment_lists import is_unrestricted
from lms.lms.access.course import render_condition
from lms.lms.access.submission import can_review_submission, reviewed_submissions


class LMSQuizViolationLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		event_type: DF.Literal["tab_switch", "no_face", "multiple_faces", "focus_loss", "camera_disconnect"]
		quiz_submission: DF.Link
		severity: DF.Literal["violation", "warning"]
		timestamp: DF.Datetime | None
	# end: auto-generated types

	pass


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""A log, and the frames attached to it, belong to the reviewers of its quiz submission."""
	if doc.is_new():
		return True
	submission = frappe.db.get_value(
		"LMS Quiz Submission", doc.quiz_submission, ["member", "quiz", "course", "batch"], as_dict=True
	)
	return bool(submission) and can_review_submission("LMS Quiz Submission", submission, user=user)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""SQL mirror of :func:`has_permission`."""
	user = user or frappe.session.user
	if is_unrestricted(user):
		return ""
	log = frappe.qb.DocType("LMS Quiz Violation Log")
	return render_condition(log.quiz_submission.isin(reviewed_submissions("LMS Quiz Submission", user)))
