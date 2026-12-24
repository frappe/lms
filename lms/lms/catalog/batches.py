"""The batch list page: cards, counts and category chips."""

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import getdate, nowtime

from lms.lms.access.batch import taught_by
from lms.lms.batches.details import BATCH_CARD_FIELDS, get_batch_card_details
from lms.lms.catalog.filters import (
	_filter_operator,
	_without_category,
	as_filter_conditions,
	can_list_unpublished,
	category_options,
	check_list_filters,
	count_matching,
	get_published_categories,
	is_self_scoped,
	restrict_to_published,
)
from lms.lms.list_filters import resolve_page_length
from lms.lms.utils import guest_access_required


# nosemgrep: security.guest-whitelisted-method - the batch list's own guest grant; guests are served only when guest access is on, and only category names of published batches.
@frappe.whitelist(allow_guest=True, methods=["POST"])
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
	restrict_batches_to_published(filters, self_scoped)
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
@frappe.whitelist(allow_guest=True, methods=["POST"])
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
	restrict_batches_to_published(filters, self_scoped)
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
@frappe.whitelist(allow_guest=True, methods=["POST"])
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
	restrict_batches_to_published(filters, self_scoped)
	total = count_matching("LMS Batch", filters)

	batch_type = get_batch_type(filters)
	if batch_type:
		total -= count_matching("LMS Batch", clock_decided_conditions(filters, batch_type))

	return total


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


def restrict_batches_to_published(filters: dict, self_scoped: bool) -> None:
	"""Like restrict_to_published, but a Drafts tab (`published: 0`) lists the drafts the caller edits."""
	if filters.get("published") == 0 and not self_scoped and not can_list_unpublished():
		editable = taught_by("LMS Batch", frappe.session.user).run(pluck="name")
		filters["name"] = ["in", editable or [""]]
		return
	restrict_to_published(filters, self_scoped)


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
