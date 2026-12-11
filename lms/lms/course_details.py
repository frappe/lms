"""What a course page and a course card show."""

import frappe
from frappe.utils import fmt_money

from lms.lms.lessons.content import get_editorjs_blocks
from lms.lms.lessons.outline import get_chapters, get_lesson_index
from lms.lms.people import get_active_graders
from lms.lms.pricing import get_price
from lms.lms.users.public import get_public_instructors, get_public_user
from lms.lms.utils import can_read_course, get_membership


def get_course_content_stats(course: str) -> dict:
	"""Counts a course's lessons and the quiz blocks across them. The lesson count is read live:
	the course's stored count waits for the hourly statistics job after a lesson is added."""
	quiz_count = 0
	lessons = 0

	for chapter in get_chapters(course):
		lesson_rows = frappe.get_all("Lesson Reference", {"parent": chapter.name}, ["lesson"])
		lessons += len(lesson_rows)
		for row in lesson_rows:
			content = frappe.db.get_value("Course Lesson", row.lesson, "content")
			for block in get_editorjs_blocks(content):
				if block.get("type") == "quiz":
					quiz_count += 1

	return {"quiz_count": quiz_count, "lessons": lessons}


def get_course_fields() -> list[str]:
	return [
		"name",
		"title",
		"tags",
		"image",
		"video_link",
		"card_gradient",
		"icon",
		"short_introduction",
		"description",
		"published",
		"upcoming",
		"featured",
		"disable_self_learning",
		"published_on",
		"category",
		"status",
		"paid_course",
		"paid_certificate",
		"course_price",
		"currency",
		"enable_country_prices",
		"enable_certification",
		"evaluation",
		"lessons",
		"enrollments",
		"rating",
		# A course built with AI: its page shows a Plan tab, and its card what passing takes.
		"built_with_ai",
		"estimated_minutes",
		"require_passing_score",
		"passing_score",
	]


def build_course_details(course: str) -> dict:
	"""The course card and page details, or {} for a course the caller may not read."""
	if not can_read_course(course):
		return {}

	course_details = frappe.db.get_value("LMS Course", course, get_course_fields(), as_dict=1)
	membership = get_membership(course)
	course_details.instructors = get_public_instructors("LMS Course", course_details.name)
	course_details.evaluator = get_public_user(next(iter(get_active_graders(course)), None))
	course_details.membership = membership
	course_details.rating_count = frappe.db.count("LMS Course Review", {"course": course})
	course_details.update(get_course_content_stats(course))
	# course_details.is_instructor = is_instructor(course_details.name)
	if course_details.paid_course or course_details.paid_certificate:
		amount, currency = get_price(
			"LMS Course",
			course_details.name,
			course_details.course_price,
			course_details.currency,
			course_details.enable_country_prices,
		)
		course_details.price = fmt_money(amount, 0, currency)

	if frappe.session.user == "Guest":
		course_details.is_instructor = False

	if course_details.membership and course_details.membership.current_lesson:
		# "Continue Learning" must not point at a locked lesson. get_lesson_gate keeps
		# the enrollment pointer when it is unlocked and substitutes the lesson the
		# student may actually open otherwise; it returns None when no gate applies.
		from lms.lms.access.lesson import get_lesson_gate

		_locked, resume = get_lesson_gate(course)
		course_details.current_lesson = get_lesson_index(resume or course_details.membership.current_lesson)

	return course_details
