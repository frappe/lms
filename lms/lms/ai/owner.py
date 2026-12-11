"""Who may build a course with AI, and running Flow's own setup on their behalf."""

from collections.abc import Iterator
from contextlib import contextmanager

import frappe
from frappe import _

from lms.lms.utils import acting_as


def can_build(course: str, user: str | None = None) -> bool:
	"""Whether the user may build this course: any of its authors."""
	from lms.lms.access.course import can_author_course

	return bool(course) and can_author_course(course, user=user or frappe.session.user)


def require_builder(course: str, user: str | None = None) -> None:
	if not can_build(course, user):
		frappe.throw(_("Only the people who build this can change it."), frappe.PermissionError)


@contextmanager
def as_system() -> Iterator[None]:
	"""Run Flow's own setup and indexing as the system. Flow keeps its agents and knowledge bases
	for System Managers; course creators reach them only through Learning's checks."""
	with acting_as("Administrator"):
		yield
