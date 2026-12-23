"""The caller's enrollments, as the course pages show them."""

from typing import Any

import frappe

from lms.lms.access.request_memo import memoize_for_request
from lms.lms.utils import hides_own_enrollment

MEMBERSHIP_FIELDS = [
	"name",
	"current_lesson",
	"progress",
	"member",
	"course",
	"purchased_certificate",
	"certificate",
]


def get_membership(course: str, member: str = None) -> frappe._dict[str, Any] | None:
	if not member:
		member = frappe.session.user
	if hides_own_enrollment(course, member):
		return None
	return get_enrollment(course, member)


@memoize_for_request
def get_enrollment(course: str, member: str) -> frappe._dict[str, Any] | None:
	"""`member`'s LMS Enrollment in `course`, or None; get_membership also honours student view."""
	filters = {"member": member, "course": course}
	return frappe.db.get_value("LMS Enrollment", filters, MEMBERSHIP_FIELDS, as_dict=True)


def get_memberships(courses: list[str]) -> dict[str, frappe._dict[str, Any]]:
	"""The caller's get_membership of each of `courses` they are enrolled in, in one query."""
	if not courses:
		return {}
	rows = frappe.get_all(
		"LMS Enrollment",
		filters={"member": frappe.session.user, "course": ["in", courses]},
		fields=MEMBERSHIP_FIELDS,
		order_by="creation desc",
	)
	memberships: dict[str, frappe._dict[str, Any]] = {}
	for row in rows:
		if not hides_own_enrollment(row.course):
			memberships.setdefault(row.course, row)
	return memberships
