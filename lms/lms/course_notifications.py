"""Telling people a course was published."""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs

from lms.lms.roles import get_email_addresses
from lms.lms.users.public import get_instructors
from lms.lms.utils import get_lms_route


def send_notification_for_published_course(course: str) -> None:
	"""Announce a newly published course once, by email or notification as LMS Settings asks."""
	send_notification = frappe.db.get_single_value("LMS Settings", "send_notification_for_published_courses")
	details = frappe.db.get_value(
		"LMS Course",
		course,
		["name", "title", "short_introduction", "owner", "published", "notification_sent"],
		as_dict=True,
	)
	if not send_notification or not details or not details.published or details.notification_sent:
		return
	if send_notification == "Email":
		send_email_notification_for_published_course(details)
	else:
		send_system_notification_for_published_course(details)
	frappe.db.set_value("LMS Course", course, "notification_sent", 1, update_modified=False)


def send_email_notification_for_published_course(course: frappe._dict) -> None:
	brand_name = frappe.db.get_single_value("Website Settings", "app_name")
	brand_logo = frappe.db.get_single_value("Website Settings", "banner_image")
	subject = _("A new course has been published on {0}").format(brand_name)
	students = frappe.get_all(
		"User", {"enabled": 1, "name": ("not in", frappe.STANDARD_USERS)}, pluck="email"
	)
	instructors = get_instructors("LMS Course", course.name)
	args = {
		"brand_logo": brand_logo,
		"brand_name": brand_name,
		"title": course.title,
		"short_introduction": course.short_introduction,
		"instructors": instructors,
		"course_url": frappe.utils.get_url(get_lms_route(f"courses/{course.name}")),
	}
	frappe.sendmail(
		recipients=list(get_email_addresses(instructor.name for instructor in instructors)),
		bcc=students,
		subject=subject,
		template="published_course_notification",
		args=args,
	)


def send_system_notification_for_published_course(course: frappe._dict) -> None:
	students = frappe.get_all("User", {"enabled": 1}, pluck="name")
	instructors = frappe.get_all(
		"Course Instructor", {"parent": course.name, "parenttype": "LMS Course"}, pluck="instructor"
	)
	publisher = instructors[0] if instructors else course.owner
	instructor_name = frappe.db.get_value("User", publisher, "full_name")
	notification = frappe._dict(
		{
			"subject": _("{0} has published a new course {1}").format(
				frappe.bold(instructor_name), frappe.bold(course.title)
			),
			"email_content": _(
				"A new course '{0}' has been published that might interest you. Check it out!"
			).format(course.title),
			"document_type": "LMS Course",
			"document_name": course.name,
			"from_user": publisher,
			"type": "Alert",
			"link": get_lms_route(f"courses/{course.name}"),
		}
	)
	make_notification_logs(notification, students)
