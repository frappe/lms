"""The course list page: cards, counts and category chips."""

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, fmt_money

from lms.lms.access.batch import taught_by
from lms.lms.catalog.filters import (
	_without_category,
	category_options,
	check_list_filters,
	get_published_categories,
	is_self_scoped,
	restrict_to_published,
)
from lms.lms.course_details import get_course_fields
from lms.lms.learner_access import get_readable_list
from lms.lms.list_filters import COURSE_SEARCH_FIELDS, get_search_term, resolve_page_length
from lms.lms.pricing import get_prices
from lms.lms.users.public import get_public_instructors_of
from lms.lms.utils import guest_access_required


# The frappectl skill calls it, and frappectl sends GET on a read-only session.
# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_courses(
	filters: dict | None = None,
	start: int = 0,
	limit_page_length: int | str | None = None,
	order_by: str | None = None,
) -> list[dict]:
	"""Course cards the caller may read, most enrolled first unless `order_by` names another listed sort.

	`filters` takes course fields plus `enrolled`, `created`, `live` (featured first) and a
	`title` search."""
	filters = check_list_filters(filters, COURSE_LIST_FILTERS)
	if order_by not in COURSE_LIST_ORDERS:
		order_by = "enrollments desc"
	# Every sort ties (no enrollments, no rating); without a tie-breaker the order,
	# and so what each page holds, changes between requests.
	order_by = f"{order_by}, name asc"

	filters, or_filters, show_featured = update_course_filters(filters)
	fields = get_course_fields()
	page_length = resolve_page_length(limit_page_length)
	start = cint(start)

	# Featured courses lead the list, and the query below excludes them, so the
	# two together are one sequence the caller pages through. Slicing has to
	# treat it that way: prepending them to a full page returned a page longer
	# than the one asked for, and since the caller advances `start` by the size
	# it asked for, the next page then repeated whatever the extras pushed past
	# the end.
	# Read only as far as the window: `len(featured)` below is the offset the rest
	# of the sequence starts at, and it is only needed when the window runs past
	# the featured rows, which is exactly when this read returned all of them.
	featured = (
		get_featured_courses(filters.copy(), or_filters, fields, start + page_length, order_by)
		if show_featured
		else []
	)
	courses = featured[start : start + page_length]
	remaining = page_length - len(courses)

	if remaining > 0:
		courses = courses + get_readable_list(
			"LMS Course",
			filters=filters,
			fields=fields,
			or_filters=or_filters,
			order_by=order_by,
			start=max(start - len(featured), 0),
			page_length=remaining,
		)

	courses = get_enrollment_details(courses)
	courses = get_course_card_details(courses)
	return courses


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(int)
def get_course_count(filters: dict | None = None) -> int:
	"""How many courses the same filters `get_courses` takes actually match.

	The list footer cannot ask `frappe.client.get_count` for this: the tabs
	filter on `enrolled`, `created` and `live`, which are not fields, and the
	title search is an or_filter. Both only exist once `update_course_filters`
	has resolved them.
	"""
	filters = check_list_filters(filters, COURSE_LIST_FILTERS)
	filters, or_filters, show_featured = update_course_filters(filters)
	total = count_readable_courses(filters, or_filters)
	if show_featured:
		# `update_course_filters` narrowed the query to featured=0 for the live
		# tab, so the featured rows it leads with are counted separately.
		total += count_readable_courses({**filters, "featured": 1}, or_filters)
	return total


# nosemgrep: security.guest-whitelisted-method - lists only published courses, served to guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_course_categories(filters: dict | None = None) -> list:
	"""The categories of the courses a list tab holds, from the filters `get_courses` takes.
	Without filters, every category used by published courses."""
	if filters is None:
		return get_published_categories("LMS Course")
	filters = _without_category(check_list_filters(filters, COURSE_LIST_FILTERS))
	self_scoped = is_self_scoped(filters)
	filters, or_filters, show_featured = update_course_filters(filters)
	if show_featured:
		filters.pop("featured", None)  # the live tab leads with its featured courses
	restrict_to_published(filters, self_scoped)
	return category_options(
		frappe.get_all(
			"LMS Course",
			filters={**filters, "category": ["is", "set"]},
			or_filters=or_filters,
			pluck="category",
			distinct=True,
			limit_page_length=0,
		)
	)


# The fields each course and batch list filters on, plus the pseudo-filters the
# update_*_filters helpers turn into real ones. Anything else, a dotted key
# into a linked record included, is refused.
COURSE_LIST_FILTERS = frozenset(
	{
		"title",
		"category",
		"certification",
		"enrolled",
		"created",
		"live",
		"published",
		"published_on",
		"upcoming",
		"paid_course",
		"rating",
	}
)


COURSE_LIST_ORDERS = frozenset({"enrollments desc", "rating desc", "published_on desc", "title asc"})


def count_readable_courses(filters: dict, or_filters: list) -> int:
	rows = get_readable_list(
		"LMS Course",
		filters=filters,
		or_filters=or_filters,
		fields=[{"COUNT": "*"}],
		order_by="",
		as_list=True,
	)
	return rows[0][0] if rows else 0


def get_course_card_details(courses: list) -> list:
	instructors = get_public_instructors_of("LMS Course", [course.name for course in courses])
	paid = [
		frappe._dict(
			name=course.name,
			amount=course.course_price,
			currency=course.currency,
			enabled=course.enable_country_prices,
		)
		for course in courses
		if course.paid_course and course.published == 1
	]
	prices = get_prices("LMS Course", paid)
	for course in courses:
		course.instructors = instructors.get(course.name, [])
		if course.name in prices:
			course.amount, course.currency = prices[course.name]
			course.price = fmt_money(course.amount, 0, course.currency)

	return courses


def update_course_filters(filters: dict) -> tuple:
	or_filters = []
	show_featured = False

	if filters.get("title"):
		or_filters = get_course_or_filters(filters)
		del filters["title"]

	if filters.get("enrolled"):
		enrolled_courses = frappe.get_all("LMS Enrollment", {"member": frappe.session.user}, pluck="course")
		filters.update({"name": ["in", enrolled_courses]})
		del filters["enrolled"]

	if filters.get("created"):
		created_courses = taught_by("LMS Course", frappe.session.user).run(pluck="name")
		filters.update({"name": ["in", created_courses]})
		del filters["created"]

	if filters.get("live"):
		filters.update({"featured": 0})
		show_featured = True
		del filters["live"]

	if filters.get("certification"):
		certified = frappe.get_all("LMS Course", {"enable_certification": 1}, pluck="name")
		if name := filters.get("name"):
			certified = [course for course in certified if course in name[1]]
		filters.update({"name": ["in", certified]})
		del filters["certification"]

	return filters, or_filters, show_featured


def get_enrollment_details(courses: list) -> list:
	"""Set the caller's enrollment, if any, as `membership` on each of `courses`, in one query."""
	if not courses:
		return courses
	memberships = {}
	for row in frappe.get_all(
		"LMS Enrollment",
		filters={"course": ["in", [course.name for course in courses]], "member": frappe.session.user},
		fields=["name", "course", "current_lesson", "progress", "member"],
		order_by="creation desc",
	):
		memberships.setdefault(row.course, row)
	for course in courses:
		if course.name in memberships:
			course.membership = memberships[course.name]
	return courses


def get_featured_courses(
	filters: dict, or_filters: list, fields: list, page_length: int, order_by: str = "enrollments desc"
) -> list:
	filters.update({"featured": 1})
	featured_courses = get_readable_list(
		"LMS Course",
		filters=filters,
		fields=fields,
		or_filters=or_filters,
		order_by=order_by,
		page_length=page_length,
	)
	return featured_courses


def get_course_or_filters(filters: dict) -> list:
	"""Courses with a title, introduction or tag word that starts with the search.

	The description is HTML, so a substring search matched markup like `href`.
	"""
	term = get_search_term(filters.get("title"))
	return [
		[field, "like", pattern]
		for field in COURSE_SEARCH_FIELDS
		for pattern in (f"{term}%", f"% {term}%", f"%,{term}%")
	]
