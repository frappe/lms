"""What the AI drafts for and teaches from: a course built with AI, or a skill until skills are
moved into courses. Both keep material in a knowledge base under the same field names, so the
material and drafting code takes either by name; the few fields a course names differently are
mapped here."""

from contextlib import contextmanager

import frappe
from frappe import _

COURSE = "LMS Course"
GOAL = "LMS Goal"

# A skill's field, by the name its course counterpart uses.
COURSE_FIELDS = {
	"outcome": "ai_goal",
	"instructions": "ai_notes",
	"learner_outcome": "short_introduction",
	"minutes": "estimated_minutes",
	"status": "ai_status",
	"courses": "source_courses",
	"proof_mastery": "require_passing_score",
	"mastery_threshold": "passing_score",
	"proof_acknowledgement": "require_acknowledgement",
	"proof_sign_off": "require_sign_off",
}

SOURCE_TABLE = {COURSE: "LMS Course Source", GOAL: "LMS Goal Course"}


def doctype(name: str) -> str:
	"""LMS Course when a course has this name, else LMS Goal. Course names are slugs of their title
	and skill names are hashes, so the two never meet."""
	return COURSE if name and frappe.db.exists(COURSE, name) else GOAL


def is_course(name: str) -> bool:
	return doctype(name) == COURSE


def field(name: str, key: str) -> str:
	"""The column that holds a skill's `key` on whatever `name` is."""
	return COURSE_FIELDS.get(key, key) if is_course(name) else key


def can_build(name: str, user: str | None = None) -> bool:
	"""Whether the user may build this: any author of a course, or a Learning admin for a skill."""
	from lms.lms.permissions import can_author_course, is_learning_admin

	if is_course(name):
		return can_author_course(name, user=user or frappe.session.user)
	return is_learning_admin(user)


def require_builder(name: str, user: str | None = None) -> None:
	if not can_build(name, user):
		frappe.throw(_("Only the people who build this can change it."), frappe.PermissionError)


@contextmanager
def as_system():
	"""Run Flow's own setup and indexing as the system. Flow keeps its agents and knowledge bases
	for System Managers; course creators reach them only through Learning's checks."""
	user = frappe.session.user
	# nosemgrep: frappe-setuser - Flow records are written as the system; the caller is put back in finally
	frappe.set_user("Administrator")
	try:
		yield
	finally:
		# nosemgrep: frappe-setuser - restores the caller after a system step
		frappe.set_user(user)


def source_table(name: str) -> str:
	return SOURCE_TABLE[doctype(name)]


def get_value(name: str, key: str):
	return frappe.db.get_value(doctype(name), name, field(name, key))


def set_value(name: str, key: str, value) -> None:
	frappe.db.set_value(doctype(name), name, field(name, key), value)


def get_doc(name: str) -> "View":
	return View(frappe.get_doc(doctype(name), name))


class View:
	"""A course read through a skill's field names, so drafting reads `doc.outcome` either way.
	Writes go through the same mapping; anything not mapped is the document's own."""

	def __init__(self, doc) -> None:
		object.__setattr__(self, "doc", doc)
		object.__setattr__(self, "is_course", doc.doctype == COURSE)

	def _name(self, key: str) -> str:
		return COURSE_FIELDS.get(key, key) if self.is_course else key

	def __getattr__(self, key: str):
		return getattr(self.doc, self._name(key))

	def __setattr__(self, key: str, value) -> None:
		setattr(self.doc, self._name(key), value)

	def append(self, key: str, row: dict):
		return self.doc.append(self._name(key), row)

	def set(self, key: str, value) -> None:
		self.doc.set(self._name(key), value)

	def db_set(self, values: dict) -> None:
		self.doc.db_set({self._name(k): v for k, v in values.items()})
