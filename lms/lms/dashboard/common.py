# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""Helpers the course and batch dashboards share: filters, paging, trends, reminders and the analytics report."""

import datetime
import re
from collections.abc import Callable
from datetime import timedelta

import frappe
from frappe import _
from frappe.query_builder import Case, Order
from frappe.utils import (
	add_days,
	cint,
	flt,
	get_datetime,
	getdate,
)
from pypika import functions as fn
from pypika.queries import QueryBuilder, Table
from pypika.terms import Criterion, Field, Term, ValueWrapper

from lms.lms.roles import Member

DASHBOARD_STAGES = ("not_started", "in_progress", "completed", "certified")


# Filters that are not stages: `inactive` narrows `in_progress`, `active` is anyone
# with activity in the last week, and the funnel steps are cumulative, each holding
# every student who got at least that far.
FUNNEL_FILTERS = ("started", "halfway", "finished", "evaluation_requested")


STUDENT_FILTERS = (*DASHBOARD_STAGES, "inactive", "active", *FUNNEL_FILTERS)


INACTIVE_AFTER_DAYS = 14


DELTA_WINDOW_DAYS = 30


TREND_WEEKS = 12


MAX_STUDENT_PAGE_LENGTH = 100


MAX_STUDENT_SEARCH_LENGTH = 140


def _newest_first(query: QueryBuilder, Enrollment: Table) -> QueryBuilder:
	return query.orderby(Enrollment.creation, order=Order.desc).orderby(Enrollment.name, order=Order.desc)


def _payment_labels() -> dict:
	return {"Paid": _("Paid"), "Pending": _("Pending"), "Free": _("Free")}


def _sheet_datetime(value: datetime.datetime | None) -> str | None:
	return get_datetime(value).strftime("%Y-%m-%d %H:%M:%S") if value else None


def _validate_stage(stage: str | None, allowed: tuple[str, ...] = STUDENT_FILTERS) -> str | None:
	if stage is None or stage == "":
		return None
	if stage not in allowed:
		frappe.throw(
			_("Stage must be one of {0}, got {1}.").format(", ".join(allowed), repr(stage)),
			title=_("Invalid stage"),
		)
	return stage


def _validate_search(search: str | None) -> str | None:
	if search is None:
		return None
	search = search.strip()
	if len(search) > MAX_STUDENT_SEARCH_LENGTH:
		frappe.throw(
			_("Search can be at most {0} characters long.").format(MAX_STUDENT_SEARCH_LENGTH),
			title=_("Invalid search"),
		)
	return search or None


def _clamp_page(start: int, page_length: int) -> tuple[int, int]:
	return max(start, 0), min(max(page_length, 1), MAX_STUDENT_PAGE_LENGTH)


def _escape_like(text: str) -> str:
	return re.sub(r"([\\%_])", r"\\\1", text)


def _student_search(search: str, User: Table, Enrollment: Table) -> Criterion:
	"""Students whose full name holds `search` or whose username starts with it; Moderators
	also match the email. Enrollment.course or .batch bounds the rows these filters scan."""
	text = _escape_like(search)
	condition = (
		User.full_name.like(f"%{text}%")
		| Enrollment.member_name.like(f"%{text}%")
		| User.username.like(f"{text}%")
	)
	if Member().is_moderator:
		condition |= User.email.like(f"%{text}%")
	return condition


def _student_email(User: Table) -> Term:
	"""The student's email for Moderators; other staff see the username alone."""
	return (User.email if Member().is_moderator else ValueWrapper(None)).as_("email")


def _contact_column() -> tuple[str, str]:
	"""The export column that tells students apart: email for Moderators, else username."""
	return ("email", _("Email")) if Member().is_moderator else ("username", _("Username"))


def _count_where(condition: Criterion) -> Term:
	return fn.Sum(Case().when(condition, 1).else_(0))


def _month_ago(now: datetime.date | datetime.datetime) -> datetime.date | datetime.datetime:
	return add_days(now, -DELTA_WINDOW_DAYS)


def _percent(part: float, whole: float) -> float | None:
	return flt(cint(part) * 100 / cint(whole), 1) if cint(whole) else None


def _trend_weeks(now: datetime.datetime) -> list:
	"""Monday of each of the last TREND_WEEKS weeks, oldest first, ending with this one."""
	this_week = getdate(now) - timedelta(days=getdate(now).weekday())
	return [this_week - timedelta(weeks=TREND_WEEKS - 1 - index) for index in range(TREND_WEEKS)]


def _week_index(column: Field, weeks: list) -> Term:
	bounds = [*weeks, weeks[-1] + timedelta(weeks=1)]
	case = Case()
	for index in range(len(weeks)):
		case = case.when((column >= str(bounds[index])) & (column < str(bounds[index + 1])), index)
	return case


def _weekly_counts(
	query: QueryBuilder, column: Field, weeks: list, count: Criterion | None = None
) -> list[int]:
	week = _week_index(column, weeks)
	end = weeks[-1] + timedelta(weeks=1)
	by_week = dict(
		query.select(week.as_("week"), count or fn.Count("*"))
		.where((column >= str(weeks[0])) & (column < str(end)))
		.groupby(week)
		.run()
	)
	return [cint(by_week.get(index)) for index in range(len(weeks))]


def _windowed_counts(
	query: QueryBuilder, column: Field, measure_of: Callable, now: datetime.date | datetime.datetime
) -> dict:
	"""`measure_of(condition)` over the last DELTA_WINDOW_DAYS and the window before it."""
	window_start = _month_ago(now)
	previous_start = add_days(now, -2 * DELTA_WINDOW_DAYS)
	current, previous = query.select(
		measure_of(column >= window_start),
		measure_of((column >= previous_start) & (column < window_start)),
	).run()[0]
	return {"current": cint(current), "previous": cint(previous)}


def _payment_status(row: frappe._dict) -> str:
	if not row.payment:
		return "Free"
	return "Paid" if row.payment_received else "Pending"
