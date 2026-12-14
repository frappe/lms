import frappe

from lms.lms.doctype.lms_course.lms_course import update_course_statistics


def execute() -> None:
	update_course_statistics()
