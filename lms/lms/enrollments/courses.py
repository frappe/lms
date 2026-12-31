"""Enrolling the caller in a course."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from lms.lms.access.course import can_edit_course
from lms.lms.learner_methods import allow_learners


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60, user_based=True)
def enroll_in_course(course: str) -> str:
	"""Enroll the caller in `course`. before_insert checks publishing, self-learning and payment."""
	# Hidden and missing read the same, so the answer does not tell which names exist.
	published = frappe.db.get_value("LMS Course", course, "published")
	if published is None or not (published or can_edit_course(course)):
		frappe.throw(_("Course not found."), frappe.DoesNotExistError)
	enrollment = frappe.get_doc(
		{"doctype": "LMS Enrollment", "course": course, "member": frappe.session.user}
	)
	# email-ids: learners may enroll through REST again once no user ID is an email.
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own enrollment, checked in before_insert
	enrollment.insert(ignore_permissions=True)
	return enrollment.name
