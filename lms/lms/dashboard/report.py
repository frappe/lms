"""What the course and batch analytics reports share."""

import datetime
import re
from collections.abc import Callable
from typing import Any

import frappe
from frappe import _
from frappe.utils import add_days, format_date, get_datetime, getdate, nowdate
from pypika.queries import QueryBuilder, Table

from lms.lms.dashboard.common import payment_labels, percent, sheet_datetime

ANALYTICS_FILE_FORMATS = ("xlsx", "pdf")


ANALYTICS_PREVIEW_FORMATS = (*ANALYTICS_FILE_FORMATS, "png")


# A table column: its heading, and the key of a student row or a function of the row for its cell.
Column = tuple[str, str | Callable[[dict], Any]]


def columns_of(rows: list[dict], columns: list[Column]) -> list[list]:
	return [[row[cell] if isinstance(cell, str) else cell(row) for _label, cell in columns] for row in rows]


def payment_sheet_columns() -> list[Column]:
	"""The sheet columns the course and batch student rows end with."""
	return [
		(_("Payment status"), lambda row: payment_labels()[row["payment_status"]]),
		(_("Amount"), "amount"),
		(_("Currency"), "currency"),
		(_("Last active"), lambda row: sheet_datetime(row["last_active"])),
		(_("Enrolled on"), lambda row: sheet_datetime(row["enrolled_on"])),
		(_("Certificate"), "certificate"),
	]


def analytics_report(
	*,
	window: tuple,
	enrolled: int,
	kpis: tuple,
	funnel: tuple[tuple[str, int], ...],
	rows: list[dict],
	sheet: list[Column],
	table: list[Column],
	**fields: Any,
) -> frappe._dict:
	"""The report of the student `rows`, laid out as the `sheet` and `table` columns."""
	if window[0] or window[1]:
		note = _(
			"Covers the {0} students who enrolled in this time frame. Their progress, activity and certificates are as of today."
		).format(enrolled)
	else:
		note = _("Covers every enrolled student. Progress, activity and certificates are as of today.")
	return frappe._dict(
		{"classes": None, "lessons": None, **fields},
		sheet_header=[label for label, _cell in sheet],
		sheet_rows=columns_of(rows, sheet),
		table_header=[label for label, _cell in table],
		table_rows=columns_of(rows, table),
		time_frame=_time_frame_label(window),
		generated_on=format_date(nowdate()),
		kpis=[{"label": label, "value": value, "suffix": suffix} for label, value, suffix in kpis],
		funnel=[
			{"label": label, "count": count, "percent": percent(count, enrolled)} for label, count in funnel
		],
		note=note,
	)


def validate_file_format(file_format: str, allowed: tuple = ANALYTICS_FILE_FORMATS) -> str:
	if file_format not in allowed:
		frappe.throw(
			_("File format must be one of {0}, got {1}.").format(", ".join(allowed), repr(file_format)),
			title=_("Invalid file format"),
		)
	return file_format


def validate_time_frame(from_date: str | None, to_date: str | None) -> tuple:
	"""The window as `(first day, last day)`, either end open; both days count in full."""
	window = (_parse_report_date(_("From date"), from_date), _parse_report_date(_("To date"), to_date))
	if window[0] and window[1] and window[0] > window[1]:
		frappe.throw(
			_(
				"The from date {0} is after the to date {1}. Pick a from date on or before the to date."
			).format(window[0], window[1]),
			title=_("Invalid time frame"),
		)
	return window


def _parse_report_date(label: str, value: object) -> datetime.date | None:
	if value is None or value == "":
		return None
	if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
		frappe.throw(
			_("{0} must be a date written as YYYY-MM-DD, got {1}.").format(label, repr(value)),
			title=_("Invalid time frame"),
		)
	try:
		return getdate(value)
	except (ValueError, frappe.ValidationError):
		frappe.throw(_("{0} {1} is not a calendar date.").format(label, value), title=_("Invalid time frame"))


def enrolled_within(query: QueryBuilder, Enrollment: Table, window: tuple) -> QueryBuilder:
	start, end = window
	if start:
		query = query.where(Enrollment.creation >= get_datetime(start))
	if end:
		query = query.where(Enrollment.creation < get_datetime(add_days(end, 1)))
	return query


def _time_frame_label(window: tuple) -> str:
	start, end = window
	if start and end:
		return _("{0} to {1}").format(format_date(start), format_date(end))
	if start:
		return _("Since {0}").format(format_date(start))
	if end:
		return _("Until {0}").format(format_date(end))
	return _("All time")


def report_date(value: datetime.datetime | None) -> str:
	return format_date(getdate(value)) if value else ""
