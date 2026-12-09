import frappe
from frappe.rate_limiter import rate_limit

from lms.lms.utils import (
	answers_as_student,
	build_batch_details,
	build_course_details,
	can_view_batch,
	guest_access_required,
)


# nosemgrep: security.guest-whitelisted-method - the batch page's courses; guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(list)
@answers_as_student("LMS Batch")
def get_batch_courses(batch: str, student_view: str | None = None) -> list[dict]:
	"""Cards of a readable batch's courses that the caller may read."""
	if not can_view_batch(batch):
		return []

	courses = []
	course_list = frappe.get_all("Batch Course", {"parent": batch}, ["name", "course"])

	for course in course_list:
		details = build_course_details(course.course)
		if details.get("name"):
			details.batch_course = course.name
			courses.append(details)

	return courses


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - published batches, or the caller's own; guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(dict)
@answers_as_student("LMS Batch")
def get_batch_details(batch: str, student_view: str | None = None) -> dict:
	"""The batch page: fields, public instructors, courses, price and the caller's rights; {} if hidden."""
	return build_batch_details(batch)
