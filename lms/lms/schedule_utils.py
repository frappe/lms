# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

"""Shared availability-window helpers for LMS Quiz and LMS Assignment."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_datetime, get_system_timezone, get_time, getdate, now_datetime

if TYPE_CHECKING:
	from lms.lms.doctype.lms_assignment.lms_assignment import LMSAssignment
	from lms.lms.doctype.lms_quiz.lms_quiz import LMSQuiz


def validate_schedule_fields(doc: Document) -> None:
	"""DocType validate for enable_scheduling / schedule_start / schedule_end.

	When scheduling is off, clear start/end so stale values are not kept.
	When on, start is required and end (if set) must be after start.
	"""
	if not doc.enable_scheduling:
		doc.schedule_start = None
		doc.schedule_end = None
		return

	if not doc.schedule_start:
		frappe.throw(_("Schedule Start is required when scheduling is enabled."))

	if doc.schedule_end:
		start = get_datetime(doc.schedule_start)
		end = get_datetime(doc.schedule_end)
		if end <= start:
			frappe.throw(_("Schedule End must be after Schedule Start."))


def get_schedule_block_reason(
	enable_scheduling: int,
	schedule_start: datetime | None,
	schedule_end: datetime | None,
	*,
	now: datetime | None = None,
) -> str | None:
	"""Return 'not_started', 'ended', or None if the window is open."""
	if not enable_scheduling:
		return None

	now = now or now_datetime()
	if schedule_start and now < get_datetime(schedule_start):
		return "not_started"
	if schedule_end and now > get_datetime(schedule_end):
		return "ended"
	return None


def assert_within_schedule(
	enable_scheduling: int,
	schedule_start: datetime | None,
	schedule_end: datetime | None,
	*,
	label: str | None = None,
) -> None:
	"""Throw if the current time is outside the availability window."""
	reason = get_schedule_block_reason(enable_scheduling, schedule_start, schedule_end)
	if not reason:
		return

	item = label or _("This item")
	if reason == "not_started":
		frappe.throw(
			_("{0} opens on {1}.").format(item, frappe.format(schedule_start, {"fieldtype": "Datetime"})),
			frappe.ValidationError,
		)
	frappe.throw(
		_("The schedule for {0} has ended.").format(item),
		frappe.ValidationError,
	)


def datetime_to_iso(value: datetime | None) -> str | None:
	"""Convert a naive system-timezone Datetime to an offset-bearing ISO string.

	Learners' browsers must not treat schedule boundaries as local wall clocks;
	ISO with an explicit offset keeps client and server windows aligned.
	"""
	if not value:
		return None
	dt = get_datetime(value)
	if dt.tzinfo is None:
		dt = dt.replace(tzinfo=ZoneInfo(get_system_timezone()))
	return dt.isoformat()


def enrich_schedule_payload(doc: dict) -> dict:
	"""Attach schedule_block_reason and offset-aware ISO timestamps for the UI."""
	doc["schedule_block_reason"] = get_schedule_block_reason(
		doc.get("enable_scheduling"),
		doc.get("schedule_start"),
		doc.get("schedule_end"),
	)
	doc["schedule_start_iso"] = datetime_to_iso(doc.get("schedule_start"))
	doc["schedule_end_iso"] = datetime_to_iso(doc.get("schedule_end"))
	return doc


def get_zone(timezone: str) -> ZoneInfo | None:
	"""None for anything that is not an IANA zone name.

	Every timezone in LMS is a free-text `Data` field. New records hold a name
	picked from `get_country_timezone_info` ("Asia/Kolkata"), older rows predate
	that control and can hold anything ("IST (GMT+5:30)").
	"""
	if not timezone:
		return None

	try:
		return ZoneInfo(timezone)
	except (KeyError, ValueError):
		return None


def now_in(timezone: str | None) -> datetime:
	"""The wall clock in `timezone`, or in the site's when that is not a zone name."""
	zone = get_zone(timezone) or ZoneInfo(get_system_timezone())
	return datetime.now(zone).replace(tzinfo=None)


def class_has_ended(live_class: dict, batch_timezone: str | None = None) -> bool:
	"""A class is held once its scheduled end has passed, in the class's own time zone."""
	if not live_class.date:
		return False
	starts = datetime.combine(getdate(live_class.date), get_time(live_class.time or "00:00:00"))
	ends = starts + timedelta(minutes=cint(live_class.duration))
	return ends <= now_in(live_class.timezone or batch_timezone)


def get_evaluation_display_timezone(course: str = None, batch: str = None) -> str:
	"""The zone evaluation slots are *shown* in. Never the zone they are stored in.

	Slots are authored and stored in the system timezone. `nowtime()`
	comparisons and the naive datetime handed to Google Calendar all depend on
	that. The batch declares the zone its cohort works in, so that is what a
	learner books against; a direct-evaluation course has no batch, and falls
	back to its own timezone, which is mandatory for an evaluation.
	"""
	if batch:
		timezone = frappe.db.get_value("LMS Batch", batch, "timezone")
		if timezone:
			return timezone

	if course:
		# Only when evaluation is set: the field `depends_on` it, so an
		# unset course can be carrying a stale value from a toggle.
		settings = frappe.db.get_value("LMS Course", course, ["evaluation", "timezone"], as_dict=True)
		if settings and settings.evaluation and settings.timezone:
			return settings.timezone

	return get_system_timezone()


def convert_from_system_timezone(date: date, time: timedelta, timezone: str) -> tuple:
	"""Move a system-time wall clock into `timezone`. Returns (date, time).

	The date comes back because conversion rolls over: an evaluator's Monday
	09:00 in Asia/Kolkata is Sunday 20:30 in America/Los_Angeles.

	A zone name we cannot resolve is legacy free text with no offset to convert
	against, so the wall clock is returned untouched: labelled, not moved.
	"""
	zone = get_zone(timezone)
	system = get_zone(get_system_timezone())
	if not zone or not system or zone.key == system.key:
		return getdate(date), get_time(time)

	moment = datetime.combine(getdate(date), get_time(time), tzinfo=system).astimezone(zone)
	return moment.date(), moment.time()


def format_timezone(timezone: str, at: datetime | None = None) -> str:
	""" "Asia/Kolkata" -> "Asia/Kolkata (GMT+5:30)".

	`at` is the instant to read the offset at: a date, a datetime, or None for
	now. It matters because the offset shifts across DST, and the slot picker
	spans 60 days.

	Mirrors frontend/src/utils/timezone.ts so an email reads the same as the
	screen it was booked from. Values that are not IANA zone names are echoed:
	they already read as a timezone to a human, and there is no safe way to
	parse them back into one.
	"""
	if not timezone:
		return ""

	zone = get_zone(timezone)
	if not zone:
		return timezone

	moment = get_datetime(at).replace(tzinfo=zone) if at else datetime.now(zone)
	total_minutes = int(moment.utcoffset().total_seconds() // 60)
	hours, minutes = divmod(abs(total_minutes), 60)
	sign = "+" if total_minutes >= 0 else "-"
	return f"{timezone} (GMT{sign}{hours}:{minutes:02d})"
