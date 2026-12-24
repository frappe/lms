"""What a course page and a course card show."""

from typing import Any, TypedDict

import frappe
from frappe.utils import fmt_money
from pypika import Case

from lms.lms.access.lesson import get_lesson_gates
from lms.lms.enrollments.memberships import get_memberships
from lms.lms.learner_access import get_readable_list
from lms.lms.lessons.content import get_editorjs_blocks
from lms.lms.lessons.outline import get_lesson_index
from lms.lms.people import get_active_graders, get_first_active_graders
from lms.lms.pricing import get_prices
from lms.lms.users.public import get_public_instructors_of, get_public_users
from lms.lms.utils import can_read_course


class CourseDetails(TypedDict, total=False):
	"""Every key is optional because a course the caller may not read answers {}."""

	name: str
	title: str
	tags: str | None
	image: str | None
	video_link: str | None
	card_gradient: str | None
	icon: str | None
	short_introduction: str
	description: str
	published: int
	upcoming: int
	featured: int
	disable_self_learning: int
	published_on: str | None
	category: str | None
	status: str | None
	paid_course: int
	paid_certificate: int
	course_price: float | None
	currency: str | None
	enable_country_prices: int
	enable_certification: int
	evaluation: int
	lessons: int
	enrollments: int
	rating: str | float | None
	built_with_ai: int
	estimated_minutes: int | None
	require_passing_score: int
	passing_score: float | None
	instructors: list[dict]
	evaluator: dict | None
	membership: dict | None
	rating_count: int
	quiz_count: int
	price: str
	is_instructor: bool
	current_lesson: str
	can_edit: bool


def get_content_stats_of(courses: list[str]) -> dict[str, dict[str, int]]:
	"""Counts each course's lessons and the quiz blocks across them, in two queries. The lesson
	count is read live: the stored count waits for the hourly statistics job after a lesson is added."""
	chapters = dict(
		frappe.get_all("Chapter Reference", {"parent": ["in", courses]}, ["chapter", "parent"], as_list=True)
	)
	stats = {course: {"quiz_count": 0, "lessons": 0} for course in courses}
	if not chapters:
		return stats
	reference = frappe.qb.DocType("Lesson Reference")
	lesson = frappe.qb.DocType("Course Lesson")
	# A lesson's content is sent only when it mentions a quiz.
	content = Case().when(lesson.content.like('%"quiz"%'), lesson.content).else_(None)
	rows = (
		frappe.qb.from_(reference)
		.join(lesson)
		.on(lesson.name == reference.lesson)
		.select(reference.parent, content)
		.where(reference.parent.isin(list(chapters)))
		.run()
	)
	for chapter, quiz_content in rows:
		course_stats = stats[chapters[chapter]]
		course_stats["lessons"] += 1
		course_stats["quiz_count"] += sum(
			block.get("type") == "quiz" for block in get_editorjs_blocks(quiz_content)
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


def build_course_details(course: str) -> CourseDetails:
	"""The course card and page details, or {} for a course the caller may not read."""
	if not can_read_course(course):
		return {}
	return get_course_card(course, next(iter(get_active_graders(course)), None))


def build_course_cards(courses: list[str]) -> list[dict[str, Any]]:
	"""build_course_details of each course the caller may read, in order, checked in one query."""
	if not courses:
		return []
	readable = set(get_readable_list("LMS Course", filters={"name": ["in", courses]}, pluck="name"))
	graders = get_first_active_graders(list(readable))
	return get_course_cards([course for course in courses if course in readable], graders)


def get_course_card(course: str, evaluator: str | None) -> dict[str, Any]:
	"""The details of a course already checked readable, with `evaluator` as its grader."""
	return get_course_cards([course], {course: evaluator})[0]


def get_course_cards(courses: list[str], evaluators: dict[str, str | None]) -> list[dict[str, Any]]:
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
	evaluator_users = get_public_users(list(evaluators.values()))
	prices = get_card_prices(list(details.values()))
	resume = get_lesson_gates(courses, memberships)
	cards = []
	for course in courses:
		card = details[course]
		card.instructors = instructors.get(course, [])
		card.evaluator = evaluator_users.get(evaluators.get(course))
		card.membership = memberships.get(course)
		card.rating_count = rating_counts.get(course, 0)
		card.update(stats[course])
		if course in prices:
			card.price = fmt_money(prices[course][0], 0, prices[course][1])
		if frappe.session.user == "Guest":
			card.is_instructor = False
		if card.membership and card.membership.current_lesson:
			# "Continue Learning" must not point at a lesson the gate has locked.
			card.current_lesson = get_lesson_index(resume.get(course) or card.membership.current_lesson)
		cards.append(card)
	return cards


def get_rating_counts(courses: list[str]) -> dict[str, int]:
	rows = frappe.get_all(
		"LMS Course Review",
		filters={"course": ["in", courses]},
		fields=["course", {"COUNT": "*", "as": "count"}],
		group_by="course",
	)
	return {row.course: row.count for row in rows}


def get_card_prices(cards: list[frappe._dict]) -> dict[str, tuple]:
	"""The price of each paid card for the caller's country, in one lookup."""
	paid = [
		frappe._dict(
			name=card.name,
			amount=card.course_price,
			currency=card.currency,
			enabled=card.enable_country_prices,
		)
		for card in cards
		if card.paid_course or card.paid_certificate
	]
	return get_prices("LMS Course", paid)
