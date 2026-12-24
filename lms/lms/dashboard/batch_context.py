"""The batch a dashboard is about: its dates, courses, assessments and classes."""

from datetime import date

import frappe
from frappe import _
from frappe.utils import getdate, now_datetime
from pypika.terms import Criterion, Field

from lms.lms.access.batch import is_batch_staff
from lms.lms.schedule_utils import class_has_ended

ASSESSMENT_FIELDS = {
	"quizzes": "LMS Quiz",
	"assignments": "LMS Assignment",
	"exercises": "LMS Programming Exercise",
}


def batch_dashboard_context(batch: str) -> frappe._dict:
	"""The batch's dates, courses, assessments and live classes, once access is checked."""
	check_batch_dashboard_access(batch)
	context = frappe.db.get_value(
		"LMS Batch",
		batch,
		["name", "start_date", "end_date", "evaluation_end_date", "seat_count", "paid_batch", "timezone"],
		as_dict=True,
	)
	context.courses = batch_courses(batch)
	context.assessments = batch_assessments(batch)
	context.classes = batch_classes(batch)
	context.course_names = [row.course for row in context.courses]
	for key, doctype in ASSESSMENT_FIELDS.items():
		context[key] = [row.assessment_name for row in context.assessments if row.assessment_type == doctype]
	context.now = now_datetime()
	today = getdate(context.now)
	start = getdate(context.start_date or today)
	end = max(getdate(context.end_date or start), start)
	context.timeline = {
		"state": "upcoming" if today < start else "ended" if today > end else "live",
		"start_date": start,
		"evaluation_end_date": context.evaluation_end_date,
	}
	context.expected = elapsed_share(start, end, today) * 100
	context.held = [row.name for row in context.classes if class_has_ended(row, context.timezone)]
	return context


def batch_courses(batch: str) -> list[frappe._dict]:
	BatchCourse = frappe.qb.DocType("Batch Course")
	return (
		frappe.qb.from_(BatchCourse)
		.select(BatchCourse.course, BatchCourse.title)
		.where((BatchCourse.parent == batch) & (BatchCourse.parenttype == "LMS Batch"))
		.orderby(BatchCourse.idx)
		.run(as_dict=True)
	)


def batch_assessments(batch: str) -> list[frappe._dict]:
	Assessment = frappe.qb.DocType("LMS Assessment")
	return (
		frappe.qb.from_(Assessment)
		.select(Assessment.assessment_type, Assessment.assessment_name)
		.where((Assessment.parent == batch) & (Assessment.parenttype == "LMS Batch"))
		.run(as_dict=True)
	)


def batch_classes(batch: str) -> list[frappe._dict]:
	LiveClass = frappe.qb.DocType("LMS Live Class")
	return (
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


def check_batch_dashboard_access(batch: str) -> None:
	if not is_batch_staff(batch):
		frappe.throw(
			_("Only this batch's instructors, evaluators and Moderators can see its dashboard."),
			frappe.PermissionError,
			title=_("Not permitted"),
		)
	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("Batch {0} does not exist.").format(batch), frappe.DoesNotExistError)


def elapsed_share(start: date, end: date, today: date) -> float:
	"""How much of the batch has gone by, from 0 before it starts to 1 once it ends."""
	days = (end - start).days + 1
	return min(max((today - start).days / days, 0), 1)


def isin(field: Field, values: list) -> Criterion:
	"""`field IN values`, which for no values matches nothing rather than being invalid SQL."""
	return field.isin(values) if values else field.isnull() & field.isnotnull()
