"""What a course page and a course card show."""

from typing import Any

import frappe
from frappe.query_builder.functions import Count
from frappe.utils import fmt_money

from lms.lms.lessons.content import get_editorjs_blocks
from lms.lms.lessons.outline import get_lesson_index
from lms.lms.people import get_active_graders, get_first_active_graders
from lms.lms.pricing import get_price
from lms.lms.users.public import get_public_instructors_of, get_public_user
from lms.lms.utils import can_read_course, get_memberships


def get_content_stats_of(courses: list[str]) -> dict[str, dict]:
	"""Counts each course's lessons and the quiz blocks across them, in two queries. The lesson
	count is read live: the stored count waits for the hourly statistics job after a lesson is added."""
	chapters = dict(
		frappe.get_all("Chapter Reference", {"parent": ["in", courses]}, ["chapter", "parent"], as_list=True)
	)
	stats = {course: {"quiz_count": 0, "lessons": 0} for course in courses}
	if not chapters:
		return stats
	rows = frappe.get_all(
		"Lesson Reference",
		{"parent": ["in", list(chapters)]},
		["parent", "lesson.content as content"],
	)
	for row in rows:
		course_stats = stats[chapters[row.parent]]
		course_stats["lessons"] += 1
		course_stats["quiz_count"] += sum(
			block.get("type") == "quiz" for block in get_editorjs_blocks(row.content)
		)
	return stats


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
	return get_course_card(course, next(iter(get_active_graders(course)), None))


def build_course_cards(courses: list[str]) -> list[dict[str, Any]]:
	"""build_course_details of each course the caller may read, in order, checked in one query."""
	from lms.lms.learner_access import get_readable_list

	if not courses:
		return []
	readable = set(get_readable_list("LMS Course", filters={"name": ["in", courses]}, pluck="name"))
	graders = get_first_active_graders(list(readable))
	return get_course_cards([course for course in courses if course in readable], graders)


def get_course_card(course: str, evaluator: str | None) -> dict[str, Any]:
	"""The details of a course already checked readable, with `evaluator` as its grader."""
	return get_course_cards([course], {course: evaluator})[0]


def get_course_cards(courses: list[str], evaluators: dict[str, str]) -> list[dict[str, Any]]:
	"""get_course_card of each of `courses`, in order, with a fixed number of queries
	for the lot; only an enrolled course's resume lesson and a regional price add one."""
	if not courses:
		return []
	details = {
		row.name: row for row in frappe.get_all("LMS Course", {"name": ["in", courses]}, get_course_fields())
	}
	memberships = get_memberships(courses)
	instructors = get_public_instructors_of("LMS Course", courses)
	rating_counts = get_rating_counts(courses)
	stats = get_content_stats_of(courses)
	cards = []
	for course in courses:
		card = details[course]
		card.instructors = instructors.get(course, [])
		card.evaluator = get_public_user(evaluators.get(course))
		card.membership = memberships.get(course, False)
		card.rating_count = rating_counts.get(course, 0)
		card.update(stats[course])
		add_price_and_resume(card)
		cards.append(card)
	return cards


def get_rating_counts(courses: list[str]) -> dict[str, int]:
	review = frappe.qb.DocType("LMS Course Review")
	return dict(
		frappe.qb.from_(review)
		.select(review.course, Count("*"))
		.where(review.course.isin(courses))
		.groupby(review.course)
		.run()
	)


def add_price_and_resume(card: frappe._dict) -> None:
	"""The card's price for the caller's country, and the lesson an enrolled learner resumes at."""
	if card.paid_course or card.paid_certificate:
		amount, currency = get_price(
			"LMS Course", card.name, card.course_price, card.currency, card.enable_country_prices
		)
		card.price = fmt_money(amount, 0, currency)

	if frappe.session.user == "Guest":
		card.is_instructor = False

	if card.membership and card.membership.current_lesson:
		# "Continue Learning" must not point at a locked lesson. get_lesson_gate keeps
		# the enrollment pointer when it is unlocked and substitutes the lesson the
		# student may actually open otherwise; it returns None when no gate applies.
		from lms.lms.access.lesson import get_lesson_gate

		_locked, resume = get_lesson_gate(card.name)
		card.current_lesson = get_lesson_index(resume or card.membership.current_lesson)
