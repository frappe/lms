# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

"""Shared availability-window helpers for LMS Quiz and LMS Assignment."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, get_system_timezone, now_datetime


def validate_schedule_fields(doc) -> None:
	"""DocType validate for enable_scheduling / schedule_start / schedule_end.

	When scheduling is off, clear start/end so stale values are not kept.
	When on, start is required and end (if set) must be after start.
	"""
	if not doc.enable_scheduling:
		doc.schedule_start = None
		doc.schedule_end = None
		return

	if getattr(doc, "scheduling_type", "Fixed") == "Based on Enrollment":
		if doc.days_after_enrollment in (None, ""):
			frappe.throw(_("Days After Enrollment is required when scheduling is based on enrollment."))
		days_after_enrollment = cint(doc.days_after_enrollment)
		if days_after_enrollment < 1:
			frappe.throw(_("Days After Enrollment must be 1 or more."))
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
	enable_scheduling,
	schedule_start,
	schedule_end,
	*,
	now=None,
	scheduling_type="Fixed",
	days_after_enrollment=0,
	quiz=None,
	user=None,
) -> str | None:
	"""Return 'not_started', 'ended', or None if the window is open."""
	if not enable_scheduling:
		return None

	now = now or now_datetime()
	if scheduling_type == "Based on Enrollment":
		schedule_start = get_quiz_enrollment_start(quiz, user, days_after_enrollment)
		if not schedule_start:
			return "not_started"
	if schedule_start and now < get_datetime(schedule_start):
		return "not_started"
	if schedule_end and now > get_datetime(schedule_end):
		return "ended"
	return None


def assert_within_schedule(
	enable_scheduling,
	schedule_start,
	schedule_end,
	*,
	label: str | None = None,
	scheduling_type="Fixed",
	days_after_enrollment=0,
	quiz=None,
	user=None,
) -> None:
	"""Throw if the current time is outside the availability window."""
	reason = get_schedule_block_reason(
		enable_scheduling,
		schedule_start,
		schedule_end,
		scheduling_type=scheduling_type,
		days_after_enrollment=days_after_enrollment,
		quiz=quiz,
		user=user,
	)
	if not reason:
		return

	item = label or _("This item")
	if reason == "not_started":
		if scheduling_type == "Based on Enrollment":
			frappe.throw(_("This quiz is not available yet."), frappe.ValidationError)
		frappe.throw(
			_("{0} opens on {1}.").format(item, frappe.format(schedule_start, {"fieldtype": "Datetime"})),
			frappe.ValidationError,
		)
	frappe.throw(
		_("The schedule for {0} has ended.").format(item),
		frappe.ValidationError,
	)


def assert_doc_within_schedule(doc, *, label: str | None = None) -> None:
	"""Convenience wrapper for a quiz/assignment document or dict."""
	assert_within_schedule(
		doc.get("enable_scheduling") if hasattr(doc, "get") else getattr(doc, "enable_scheduling", 0),
		doc.get("schedule_start") if hasattr(doc, "get") else getattr(doc, "schedule_start", None),
		doc.get("schedule_end") if hasattr(doc, "get") else getattr(doc, "schedule_end", None),
		scheduling_type=doc.get("scheduling_type") if hasattr(doc, "get") else getattr(doc, "scheduling_type", "Fixed"),
		days_after_enrollment=doc.get("days_after_enrollment") if hasattr(doc, "get") else getattr(doc, "days_after_enrollment", 0),
		quiz=doc.get("name") if hasattr(doc, "get") else getattr(doc, "name", None),
		label=label,
	)


def get_quiz_enrollment_start(quiz, user=None, days_after_enrollment=0):
	if not quiz:
		return None
	user = user or frappe.session.user

	batch = frappe.qb.DocType("LMS Assessment")
	batch_enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	batch_rows = (
		frappe.qb.from_(batch_enrollment)
		.join(batch)
		.on(batch.parent == batch_enrollment.batch)
		.select(batch_enrollment.creation)
		.where(
			(batch.assessment_type == "LMS Quiz")
			& (batch.assessment_name == quiz)
			& (batch.parenttype == "LMS Batch")
			& (batch_enrollment.member == user)
		)
		.orderby(batch_enrollment.creation)
		.limit(1)
	).run(pluck=True)
	if batch_rows:
		return add_days(get_datetime(batch_rows[0]), int(days_after_enrollment or 0))

	course = frappe.db.get_value("LMS Quiz", quiz, "course")
	if not course:
		lesson = frappe.db.get_value("LMS Quiz", quiz, "lesson")
		chapter = frappe.db.get_value("Course Lesson", lesson, "chapter") if lesson else None
		course = frappe.db.get_value("Course Chapter", chapter, "course") if chapter else None
	if not course:
		return None

	creation = frappe.db.get_value(
		"LMS Enrollment", {"course": course, "member": user}, "creation", order_by="creation asc"
	)
	return add_days(get_datetime(creation), int(days_after_enrollment or 0)) if creation else None


def datetime_to_iso(value) -> str | None:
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
	scheduling_type = doc.get("scheduling_type", "Fixed")
	effective_start = doc.get("schedule_start")
	if scheduling_type == "Based on Enrollment":
		effective_start = get_quiz_enrollment_start(
			doc.get("name"), frappe.session.user, doc.get("days_after_enrollment", 0)
		)
	doc["schedule_block_reason"] = get_schedule_block_reason(
		doc.get("enable_scheduling"),
		effective_start,
		doc.get("schedule_end"),
		scheduling_type=scheduling_type,
		days_after_enrollment=doc.get("days_after_enrollment", 0),
		quiz=doc.get("name"),
	)
	doc["schedule_start_iso"] = datetime_to_iso(effective_start)
	doc["schedule_end_iso"] = datetime_to_iso(doc.get("schedule_end"))
	return doc
