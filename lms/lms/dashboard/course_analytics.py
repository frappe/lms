"""The course analytics sheet: preview, print and export."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, now_datetime
from pypika import functions as fn

from lms.lms.analytics_report import report_image_html, report_preview, send_analytics
from lms.lms.dashboard.common import (
	_contact_column,
	_newest_first,
	_payment_labels,
	_percent,
	_sheet_datetime,
)
from lms.lms.dashboard.course_members import (
	ACTIVE_WINDOW_DAYS,
	_check_dashboard_access,
	_course_lesson_names,
	_course_students_query,
	_scored,
	_student_row,
)
from lms.lms.dashboard.report import (
	ANALYTICS_PREVIEW_FORMATS,
	_analytics_report,
	_enrolled_within,
	_report_date,
	_validate_file_format,
	_validate_time_frame,
)
from lms.lms.dashboard.results import _course_lessons
from lms.lms.student_view import learner_condition


@frappe.whitelist(methods=["GET"])
def export_course_analytics(
	course: str, file_format: str = "xlsx", from_date: str | None = None, to_date: str | None = None
) -> None:
	"""The course's analytics for students who enrolled between the dates, as an Excel or PDF download."""
	_check_dashboard_access(course)
	file_format = _validate_file_format(file_format)
	window = _validate_time_frame(from_date, to_date)
	send_analytics(_course_analytics(course, window), file_format)


@frappe.whitelist(methods=["GET"])
def get_course_analytics_report(course: str, from_date: str | None = None, to_date: str | None = None) -> str:
	"""The course's analytics report as HTML, for the browser to draw as an image."""
	_check_dashboard_access(course)
	window = _validate_time_frame(from_date, to_date)
	return report_image_html(_course_analytics(course, window))


@frappe.whitelist(methods=["GET"])
def get_course_analytics_preview(
	course: str, file_format: str = "xlsx", from_date: str | None = None, to_date: str | None = None
) -> dict:
	"""What exporting the course's analytics in this format would hold, with the students capped."""
	_check_dashboard_access(course)
	file_format = _validate_file_format(file_format, ANALYTICS_PREVIEW_FORMATS)
	window = _validate_time_frame(from_date, to_date)
	return report_preview(_course_analytics(course, window), file_format)


def _course_analytics(course: str, window: tuple) -> frappe._dict:
	"""The students who enrolled in the window, their headline numbers and how far they got."""
	lessons = _course_lesson_names(course)
	query, fields, Enrollment = _course_students_query(course, lessons, None, None)
	query = _enrolled_within(query, Enrollment, window)
	scored = _scored(course)
	rows = [
		_student_row(row, len(lessons), scored)
		for row in _newest_first(query.select(*fields), Enrollment).run(as_dict=True)
	]
	enrolled = len(rows)
	to_finish = max(len(lessons), 1)
	active_since = add_days(now_datetime(), -ACTIVE_WINDOW_DAYS)
	certified = sum(1 for row in rows if row["certificate"])
	finished = sum(1 for row in rows if row["stage"] in ("completed", "certified"))
	active = sum(1 for row in rows if row["last_active"] and get_datetime(row["last_active"]) >= active_since)
	stage_labels = _course_stage_labels()
	contact, contact_label = _contact_column()
	return _analytics_report(
		kind_label=_("Course analytics"),
		name=course,
		title=frappe.db.get_value("LMS Course", course, "title") or course,
		window=window,
		enrolled=enrolled,
		kpis=(
			(_("Enrolled"), enrolled, ""),
			(_("Active (7 days)"), active, ""),
			(_("Completion rate"), _percent(finished, enrolled), "%"),
			(_("Certified"), certified, ""),
		),
		funnel=(
			(_("Enrolled"), enrolled),
			(_("Started"), sum(1 for row in rows if row["stage"] != "not_started")),
			(
				_("Halfway"),
				sum(1 for row in rows if row["certificate"] or row["lessons_completed"] * 2 >= to_finish),
			),
			(_("Finished"), finished),
			(_("Certified"), certified),
		),
		lessons=_lesson_completions(course, window),
		sheet_header=_course_sheet_header(contact_label),
		sheet_rows=[_course_sheet_row(row, len(lessons), contact) for row in rows],
		table_header=[
			_("Name"),
			contact_label,
			_("Stage"),
			_("Progress"),
			_("Last active"),
			_("Enrolled on"),
		],
		table_rows=[
			[
				row["member_name"],
				row[contact],
				stage_labels[row["stage"]],
				f"{flt(row['progress'], 0):g}%",
				_report_date(row["last_active"]),
				_report_date(row["enrolled_on"]),
			]
			for row in rows
		],
	)


def _lesson_completions(course: str, window: tuple) -> list[dict]:
	"""How many of the window's students completed each lesson, in course order."""
	Progress = frappe.qb.DocType("LMS Course Progress")
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	query = (
		frappe.qb.from_(Progress)
		.join(Enrollment)
		.on((Enrollment.member == Progress.member) & (Enrollment.course == Progress.course))
		.select(Progress.lesson, fn.Count(Progress.member).distinct())
		.where((Progress.course == course) & (Progress.status == "Complete") & learner_condition(Enrollment))
		.groupby(Progress.lesson)
	)
	completed = dict(_enrolled_within(query, Enrollment, window).run())
	return [
		{"title": row.lesson_title or row.lesson, "completed": cint(completed.get(row.lesson))}
		for row in _course_lessons([course])
	]


def _course_sheet_header(contact_label: str) -> list[str]:
	return [
		_("Name"),
		contact_label,
		_("Stage"),
		_("Lessons completed"),
		_("Total lessons"),
		_("Progress (%)"),
		_("Payment status"),
		_("Amount"),
		_("Currency"),
		_("Last active"),
		_("Enrolled on"),
		_("Certificate"),
	]


def _course_stage_labels() -> dict:
	return {
		"not_started": _("Not started"),
		"in_progress": _("In progress"),
		"completed": _("Completed"),
		"certified": _("Certified"),
	}


def _course_sheet_row(row: dict, total_lessons: int, contact: str) -> list:
	return [
		row["member_name"],
		row[contact],
		_course_stage_labels()[row["stage"]],
		row["lessons_completed"],
		total_lessons,
		flt(row["progress"], 2),
		_payment_labels()[row["payment_status"]],
		row["amount"],
		row["currency"],
		_sheet_datetime(row["last_active"]),
		_sheet_datetime(row["enrolled_on"]),
		row["certificate"],
	]
