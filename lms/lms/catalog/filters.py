"""The filters the course and batch lists share."""

import frappe
from frappe import _
from frappe.utils import escape_html

from lms.lms.list_filters import check_filter_value
from lms.lms.roles import Member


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


SELF_SCOPED_FILTERS = ("created", "enrolled")


def can_list_unpublished(user: str = None) -> bool:
	"""Whether a caller may see draft rows in a list that is not self-scoped."""
	user = user or frappe.session.user
	if user == "Guest":
		return False
	return Member(user).is_moderator


def _filter_operator(value: object) -> str:
	if isinstance(value, list | tuple) and value:
		return str(value[0])
	return ""
