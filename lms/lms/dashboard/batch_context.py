"""The batch a dashboard is about: its dates, courses, assessments and classes."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe import _
from frappe.utils import cint, get_system_timezone, get_time, getdate, now_datetime
from pypika.terms import Criterion, Field

from lms.lms.access.batch import can_author_batch


def _batch_dashboard_context(batch: str) -> frappe._dict:
	"""The batch's dates, courses, assessments and live classes, once access is checked."""
	_check_batch_dashboard_access(batch)
	context = frappe.db.get_value(
		"LMS Batch",
		batch,
		["name", "start_date", "end_date", "evaluation_end_date", "seat_count", "paid_batch", "timezone"],
		as_dict=True,
	)
	BatchCourse = frappe.qb.DocType("Batch Course")
	Assessment = frappe.qb.DocType("LMS Assessment")
	LiveClass = frappe.qb.DocType("LMS Live Class")
	context.courses = (
		frappe.qb.from_(BatchCourse)
		.select(BatchCourse.course, BatchCourse.title)
		.where((BatchCourse.parent == batch) & (BatchCourse.parenttype == "LMS Batch"))
		.orderby(BatchCourse.idx)
		.run(as_dict=True)
	)
	context.assessments = (
		frappe.qb.from_(Assessment)
		.select(Assessment.assessment_type, Assessment.assessment_name)
		.where((Assessment.parent == batch) & (Assessment.parenttype == "LMS Batch"))
		.run(as_dict=True)
	)
	context.classes = (
		frappe.qb.from_(LiveClass)
		.select(
			LiveClass.name,
			LiveClass.title,
			LiveClass.date,
			LiveClass.time,
			LiveClass.duration,
			LiveClass.timezone,
		)
		.where(LiveClass.batch_name == batch)
		.orderby(LiveClass.date)
		.orderby(LiveClass.time)
		.run(as_dict=True)
	)

	def of_type(doctype: str) -> list[str]:
		return [row.assessment_name for row in context.assessments if row.assessment_type == doctype]

	context.course_names = [row.course for row in context.courses]
	context.quizzes = of_type("LMS Quiz")
	context.assignments = of_type("LMS Assignment")
	context.exercises = of_type("LMS Programming Exercise")
	context.now = now_datetime()
	today = getdate(context.now)
	start = getdate(context.start_date or today)
	end = max(getdate(context.end_date or start), start)
	context.timeline = {
		"state": "upcoming" if today < start else "ended" if today > end else "live",
		"start_date": start,
		"evaluation_end_date": context.evaluation_end_date,
	}
	context.expected = _elapsed_share(start, end, today) * 100
	context.held = [row.name for row in context.classes if _class_has_ended(row, context.timezone)]
	return context


def _check_batch_dashboard_access(batch: str) -> None:
	if not can_author_batch(batch):
		frappe.throw(
			_("Only this batch's instructors, evaluators and Moderators can see its dashboard."),
			frappe.PermissionError,
			title=_("Not permitted"),
		)
	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("Batch {0} does not exist.").format(batch), frappe.DoesNotExistError)


def _elapsed_share(start: date, end: date, today: date) -> float:
	"""How much of the batch has gone by, from 0 before it starts to 1 once it ends."""
	days = (end - start).days + 1
	return min(max((today - start).days / days, 0), 1)


def _class_has_ended(live_class: frappe._dict, batch_timezone: str | None) -> bool:
	"""A class is held once its scheduled end has passed, in the class's own time zone."""
	if not live_class.date:
		return False
	starts = datetime.combine(getdate(live_class.date), get_time(live_class.time or "00:00:00"))
	ends = starts + timedelta(minutes=cint(live_class.duration))
	return ends <= _now_in(live_class.timezone or batch_timezone)


def _now_in(timezone: str | None) -> datetime:
	try:
		zone = ZoneInfo(timezone or get_system_timezone())
	except (ValueError, ZoneInfoNotFoundError):
		zone = ZoneInfo(get_system_timezone())
	return datetime.now(zone).replace(tzinfo=None)


def _isin(field: Field, values: list) -> Criterion:
	"""`field IN values`, which for no values matches nothing rather than being invalid SQL."""
	return field.isin(values) if values else field.isnull() & field.isnotnull()
