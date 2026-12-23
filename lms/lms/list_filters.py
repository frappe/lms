"""Checking the filters and paging a caller sends to a list."""

from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, escape_html

LIST_FILTER_OPERATORS = frozenset({"=", "!=", "<", "<=", ">", ">=", "like", "not like", "is"})


LIST_FILTER_SET_OPERATORS = frozenset({"in", "not in"})


def check_filter_value(field: str, value: object) -> None:
	"""A plain value, or an [operator, value] pair with a known operator; `in` and
	`not in` also take a list of plain values."""
	if is_plain_filter_value(value):
		return
	if isinstance(value, list | tuple) and len(value) == 2 and isinstance(value[0], str):
		operator, operand = value[0].lower(), value[1]
		if operator in LIST_FILTER_SET_OPERATORS and isinstance(operand, list | tuple):
			if all(is_plain_filter_value(v) for v in operand):
				return
		elif operator in LIST_FILTER_OPERATORS | LIST_FILTER_SET_OPERATORS and is_plain_filter_value(operand):
			return
	frappe.throw(
		_("The filter on {0} is not in a form this list accepts.").format(
			frappe.bold(escape_html(str(field)))
		)
	)


def is_plain_filter_value(value: object) -> bool:
	return value is None or isinstance(value, str | int | float | bool | date)


DEFAULT_PAGE_LENGTH = 24


MAX_PAGE_LENGTH = 120


def resolve_page_length(
	limit_page_length: int | str | None = None, default: int = DEFAULT_PAGE_LENGTH
) -> int:
	"""How many rows a list endpoint returns for a client-supplied page size.

	`createListResource` sends `limit_page_length` and advances `start` by the
	same number, so an endpoint that ignores it hands back a page of a different
	size and the next page repeats rows. Bounded because these endpoints are
	open to guests and an unbounded page size is a cheap way to ask for a table.
	"""
	page_length = cint(limit_page_length) or default
	return min(max(page_length, 1), MAX_PAGE_LENGTH)


COURSE_SEARCH_FIELDS = ("title", "short_introduction", "tags")


def get_search_term(value: str | tuple[str, str]) -> str:
	"""The typed text from a plain value or a `["like", "%text%"]` filter."""
	if isinstance(value, list | tuple):
		value = value[1]
	return str(value).strip("%").strip()
