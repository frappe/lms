# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

from typing import TypedDict

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.lesson import can_access_lesson
from lms.lms.learner_methods import allow_learners

NOTE_FIELDS = ("color", "highlighted_text", "note")


class NoteRow(TypedDict):
	name: str
	color: str
	highlighted_text: str | None
	note: str | None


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

	def validate(self) -> None:
		"""Frappe sets `owner` once, from the session. `member` names the same learner."""
		self.member = self.owner


# email-ids: learners may keep notes through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["GET"])
def get_notes(lesson: str) -> list[NoteRow]:
	"""The caller's notes and highlights on `lesson`."""
	return frappe.get_all(
		"LMS Lesson Note",
		{"lesson": lesson, "member": frappe.session.user},
		["name", *NOTE_FIELDS],
	)


@allow_learners
@frappe.whitelist(methods=["POST"])
def save_note(
	lesson: str,
	name: str | None = None,
	color: str | None = None,
	highlighted_text: str | None = None,
	note: str | None = None,
) -> NoteRow:
	"""Create a note on a lesson the caller can open, or update the given fields of one of
	the caller's notes."""
	doc = get_own_note(name) if name else frappe.new_doc("LMS Lesson Note", lesson=lesson)
	if doc.is_new() and not can_access_lesson(lesson):
		frappe.throw(_("You do not have access to this lesson."), frappe.PermissionError)
	values = {"color": color, "highlighted_text": highlighted_text, "note": note}
	doc.update({field: value for field, value in values.items() if value is not None})
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own note, checked above
	doc.save(ignore_permissions=True)
	return {"name": doc.name, **{field: doc.get(field) for field in NOTE_FIELDS}}


@allow_learners
@frappe.whitelist(methods=["POST"])
def delete_note(name: str) -> None:
	"""Delete one of the caller's notes."""
	# nosemgrep: lms-unjustified-ignore-permissions - get_own_note checks the caller owns it
	get_own_note(name).delete(ignore_permissions=True)


def get_own_note(name: str) -> Document:
	doc = frappe.get_doc("LMS Lesson Note", name)
	if doc.member != frappe.session.user:
		frappe.throw(_("You can only change your own notes."), frappe.PermissionError)
	return doc
