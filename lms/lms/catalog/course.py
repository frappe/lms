"""The course page: its details, related courses and deletion."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from lms.lms.access.authored import owns
from lms.lms.access.course import can_edit_course
from lms.lms.course_details import CourseDetails, build_course_cards, build_course_details
from lms.lms.utils import answers_as_student, can_read_course, guest_access_required, require_existing


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(dict)
@answers_as_student("LMS Course")
def get_course_details(course: str, student_view: str | None = None) -> CourseDetails:
	"""The course page: card fields, public instructors, the caller's membership and resume point.
	`can_edit` is the course's own author rule. {} when the caller may not read the course."""
	details = build_course_details(course)
	if details:
		# can_edit_course from the card: the caller's own Course Instructor row is already in it.
		details["can_edit"] = owns("LMS Course", course) or any(
			instructor.get("name") == frappe.session.user for instructor in details["instructors"]
		)
	return details


# nosemgrep: security.guest-whitelisted-method - can_read_course gates it, and guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_related_courses(course: str) -> list[dict]:
	"""Cards of the related courses the caller may read, for a course they may read."""
	if not can_read_course(course):
		return []
	# A related course unpublished after it was tagged is left out, not sent as a blank card.
	return build_course_cards(
		frappe.get_all("Related Courses", {"parent": course}, order_by="idx", pluck="course")
	)


@frappe.whitelist(methods=["POST"])
def delete_course(course: str) -> None:
	"""Delete a course with its outline and learner records, for its authors."""
	if not can_edit_course(course):
		frappe.throw(_("You do not have permission to delete this course."), frappe.PermissionError)
	require_existing("LMS Course", course)
	frappe.delete_doc("LMS Course", course)
