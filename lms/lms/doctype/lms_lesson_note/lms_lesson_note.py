# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from pypika.terms import LiteralValue

from lms.lms.access.course import _course_read_condition, render_condition


class LMSLessonNote(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		color: DF.Literal["Red", "Blue", "Green", "Yellow", "Purple"]
		course: DF.Link | None
		highlighted_text: DF.SmallText | None
		lesson: DF.Link
		member: DF.Link
		note: DF.TextEditor | None
	# end: auto-generated types

	pass


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""A lesson note is private to the learner who wrote it. Moderators and site
	administrators keep access; the instructors of the course do not."""
	user = user or frappe.session.user
	if _course_read_condition(user) is None:
		return True
	# Judged by the STORED member too, or relabelling it would hand a note over.
	stored = None if doc.is_new() else frappe.db.get_value(doc.doctype, doc.name, "member")
	return doc.get("member") == user and (doc.is_new() or stored == user)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`, as SQL."""
	user = user or frappe.session.user
	if _course_read_condition(user) is None:
		return ""
	note = frappe.qb.DocType("LMS Lesson Note")
	return render_condition(note.member == LiteralValue(frappe.db.escape(user)))
