"""The course and batch list pages: cards, counts and category chips."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, escape_html, fmt_money, getdate, nowtime

from lms.lms.batches.details import BATCH_CARD_FIELDS, get_batch_card_details
from lms.lms.course_details import get_course_fields
from lms.lms.pricing import get_price
from lms.lms.roles import Member
from lms.lms.utils import (
	COURSE_SEARCH_FIELDS,
	check_filter_value,
	get_public_instructors,
	get_search_term,
	guest_access_required,
	resolve_page_length,
)


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=500, seconds=60 * 60)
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
	from lms.lms.learner_access import get_readable_list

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
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=500, seconds=60 * 60)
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


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=500, seconds=60 * 60)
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


# nosemgrep: security.guest-whitelisted-method - the batch list's own guest grant; guests are served only when guest access is on, and only category names of published batches.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(list)
def get_batch_categories(filters: dict | None = None) -> list:
	"""The categories of the batches a list tab holds, from the filters `get_batches` takes.
	Without filters, every category used by published batches."""
	if filters is None:
		return get_published_categories("LMS Batch")
	filters = _without_category(check_list_filters(filters, BATCH_LIST_FILTERS))
	self_scoped = is_self_scoped(filters)
	update_batch_filters(filters)
	restrict_to_published(filters, self_scoped)
	# Today's batches fall in a tab by the time of day, as the list settles them.
	conditions = exclude_batches_the_clock_decides(filters)
	if isinstance(conditions, dict):
		conditions = as_filter_conditions(conditions)
	return category_options(
		frappe.get_all(
			"LMS Batch",
			filters=[*conditions, ["category", "is", "set"]],
			pluck="category",
			distinct=True,
			limit_page_length=0,
		)
	)


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(list)
def get_batches(
	filters: dict | None = None,
	start: int = 0,
	order_by: str | None = "start_date",
	limit_page_length: int | str | None = None,
) -> list[dict]:
	"""Batch cards the caller may read, by start date; `filters` takes batch fields plus `enrolled` and `created`."""
	filters = check_list_filters(filters, BATCH_LIST_FILTERS)
	# Batches sort by start date only; anything else falls back to the default.
	order_by = " ".join(order_by.lower().split()) if isinstance(order_by, str) else ""
	if order_by not in BATCH_LIST_ORDERS:
		order_by = "start_date"

	self_scoped = is_self_scoped(filters)
	update_batch_filters(filters)
	restrict_to_published(filters, self_scoped)
	# Batches share start dates; the name keeps the order, and so each page, stable.
	direction = "desc" if order_by.endswith("desc") else "asc"
	order_by = f"start_date {direction}, name {direction}"

	batches = frappe.get_all(
		"LMS Batch",
		filters=exclude_batches_the_clock_decides(filters),
		fields=BATCH_CARD_FIELDS,
		order_by=order_by,
		start=start,
		page_length=resolve_page_length(limit_page_length),
	)

	batches = get_batch_card_details(batches)
	return batches


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(int)
def get_batch_count(filters: dict | None = None) -> int:
	"""How many batches the same filters `get_batches` takes actually match.

	The list footer cannot ask `frappe.client.get_count` for this: Active,
	Upcoming and Archived turn on the time of day, which `filters` cannot say.

	Counted as two COUNTs rather than by fetching the rows and repeating that
	pass over them: the endpoint is open to guests, so the work it does must not
	grow with the number of batches on the site.
	"""
	filters = check_list_filters(filters, BATCH_LIST_FILTERS)

	self_scoped = is_self_scoped(filters)
	update_batch_filters(filters)
	restrict_to_published(filters, self_scoped)
	total = count_matching("LMS Batch", filters)

	batch_type = get_batch_type(filters)
	if batch_type:
		total -= count_matching("LMS Batch", clock_decided_conditions(filters, batch_type))

	return total


def is_self_scoped(filters: dict) -> bool:
	"""True when the list is already narrowed to rows that belong to the caller.

	`created` and `enrolled` are resolved into a `name in (...)` over the caller's
	own courses / enrolments, so a draft reached through them is one the caller
	authored or is already inside.
	"""
	return any(filters.get(key) for key in SELF_SCOPED_FILTERS)


def restrict_to_published(filters: dict, self_scoped: bool) -> None:
	"""Pin `published` for callers not entitled to drafts, in place.

	The batch list is whitelisted with allow_guest and hands caller-supplied
	filters straight to the query, so `{"published": 0}` used to return every
	unpublished row to anyone who asked. The caller's value is
	overwritten, not defaulted: it is the value being abused.
	"""
	if self_scoped or can_list_unpublished():
		return
	filters["published"] = 1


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


BATCH_LIST_FILTERS = frozenset(
	{
		"title",
		"category",
		"certification",
		"enrolled",
		"created",
		"start_date",
		"end_date",
		"published",
		"paid_batch",
		"medium",
	}
)


BATCH_LIST_ORDERS = frozenset({"start_date", "start_date asc", "start_date desc"})


def check_list_filters(filters: dict | None, allowed: frozenset) -> dict:
	"""Filters for a list open to guests, limited to the fields that list offers."""
	filters = filters or {}
	if not isinstance(filters, dict):
		frappe.throw(_("Filters must be given as field and value pairs."))
	for field, value in filters.items():
		if field not in allowed:
			frappe.throw(
				_("{0} is not a filter this list accepts.").format(frappe.bold(escape_html(str(field))))
			)
		check_filter_value(field, value)
	return filters


def count_readable_courses(filters: dict, or_filters: list) -> int:
	from lms.lms.learner_access import get_readable_list

	rows = get_readable_list(
		"LMS Course",
		filters=filters,
		or_filters=or_filters,
		fields=[{"COUNT": "*"}],
		order_by="",
		as_list=True,
	)
	return rows[0][0] if rows else 0


def count_matching(doctype: str, filters: dict | list, or_filters: dict | list = None) -> int:
	"""Return row count for filters, including OR filters."""
	if not or_filters:
		return frappe.db.count(doctype, filters)
	return frappe.get_all(
		doctype, filters=filters, or_filters=or_filters, fields=[{"COUNT": "*"}], order_by="", as_list=True
	)[0][0]


def as_filter_conditions(filters: dict) -> list:
	"""The same filters as a list of conditions, which can hold two per field."""
	conditions = []
	for field, value in filters.items():
		if isinstance(value, list | tuple):
			conditions.append([field, value[0], value[1]])
		else:
			conditions.append([field, "=", value])
	return conditions


def _without_category(filters: dict) -> dict:
	"""A list's filters without the chosen category or the search, which the chips do not follow."""
	return {key: value for key, value in filters.items() if key not in ("category", "title")}


def category_options(categories: list[str]) -> list:
	"""Categories as chip options, sorted, after a clear option."""
	return [{"label": "", "value": None}] + [
		{"label": category, "value": category} for category in sorted(set(categories))
	]


def get_published_categories(doctype: str) -> list:
	"""Categories of published records, after a clear option. Bounded, so unpaged."""
	rows = frappe.get_all(
		doctype,
		filters={"published": 1, "category": ["is", "set"]},
		pluck="category",
		distinct=True,
		order_by="category asc",
		limit_page_length=0,
	)
	return [{"label": "", "value": None}] + [{"label": category, "value": category} for category in rows]


def get_course_card_details(courses: list) -> list:
	for course in courses:
		course.instructors = get_public_instructors("LMS Course", course.name)

		if course.paid_course and course.published == 1:
			course.amount, course.currency = get_price(
				"LMS Course", course.name, course.course_price, course.currency, course.enable_country_prices
			)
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
		created_courses = frappe.get_all(
			"Course Instructor",
			{"instructor": frappe.session.user, "parenttype": "LMS Course"},
			pluck="parent",
		)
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
	for course in courses:
		filters = {
			"course": course.name,
			"member": frappe.session.user,
		}

		if frappe.db.exists("LMS Enrollment", filters):
			course.membership = frappe.db.get_value(
				"LMS Enrollment",
				filters,
				["name", "course", "current_lesson", "progress", "member"],
				as_dict=1,
			)

	return courses


def get_featured_courses(
	filters: dict, or_filters: list, fields: list, page_length: int, order_by: str = "enrollments desc"
) -> list:
	from lms.lms.learner_access import get_readable_list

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


def update_batch_filters(filters: dict) -> None:
	"""Turns the pseudo-filters the batch list offers into real ones, in place."""
	if filters.get("enrolled"):
		enrolled_batches = frappe.get_all(
			"LMS Batch Enrollment", {"member": frappe.session.user}, pluck="batch"
		)
		filters.update({"name": ["in", enrolled_batches]})
		del filters["enrolled"]

	if filters.get("created"):
		created_batches = frappe.get_all(
			"Course Instructor",
			{"instructor": frappe.session.user, "parenttype": "LMS Batch"},
			pluck="parent",
		)
		filters.update({"name": ["in", created_batches or [""]]})
		del filters["created"]


def exclude_batches_the_clock_decides(filters: dict) -> dict | list:
	"""`filters` without the batches today's clock drops from the tab.

	Excluded in the query, not after it: dropping rows from a page the database
	already cut made the page short, which reads as the last page.
	"""
	batch_type = get_batch_type(filters)
	if not batch_type:
		return filters
	dropped = frappe.get_all("LMS Batch", clock_decided_conditions(filters, batch_type), pluck="name")
	if not dropped:
		return filters
	return [*as_filter_conditions(filters), ["name", "not in", dropped]]


def clock_decided_conditions(filters: dict, batch_type: str) -> list:
	"""The matching batches the time of day drops from a tab.

	Only today's are ever in question. Every other date the query has already
	settled. Upcoming drops the ones already under way; Archived, the ones still
	to come; Active, the ones that have already ended. Conditions are added rather
	than replacing the caller's date filter, so a tab asking for `start_date > today`
	still counts nothing today.
	"""
	if batch_type == "active":
		return as_filter_conditions(filters) + [
			["end_date", "=", getdate()],
			["end_time", "<", nowtime()],
		]

	started = "<" if batch_type == "upcoming" else ">="
	return as_filter_conditions(filters) + [
		["start_date", "=", getdate()],
		["start_time", started, nowtime()],
	]


def get_batch_type(filters: dict) -> str | None:
	if ">" in _filter_operator(filters.get("end_date")):
		return "active"
	start_op = _filter_operator(filters.get("start_date"))
	if ">" in start_op:
		return "upcoming"
	if "<" in start_op:
		return "archived"
	return None


SELF_SCOPED_FILTERS = ("created", "enrolled")


def can_list_unpublished(user: str = None) -> bool:
	"""Whether a caller may see draft rows in a list that is not self-scoped."""
	user = user or frappe.session.user
	if user == "Guest":
		return False
	return Member(user).is_moderator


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


def _filter_operator(value) -> str:
	if isinstance(value, list | tuple) and value:
		return str(value[0])
	return ""
