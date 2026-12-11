"""The batch analytics sheet: preview, print and export."""

import frappe
from frappe import _
from frappe.utils import cint, flt
from pypika import functions as fn

from lms.lms.analytics_report import IMAGE_STUDENTS, report_html, report_preview, send_analytics
from lms.lms.dashboard.batch_context import _batch_dashboard_context, _isin
from lms.lms.dashboard.batch_members import _batch_student_row, _batch_students_query
from lms.lms.dashboard.common import (
	_contact_column,
	_newest_first,
	_payment_labels,
	_percent,
	_sheet_datetime,
)
from lms.lms.dashboard.report import (
	ANALYTICS_PREVIEW_FORMATS,
	_analytics_report,
	_enrolled_within,
	_report_date,
	_validate_file_format,
	_validate_time_frame,
)
from lms.lms.student_view import batch_learners


@frappe.whitelist(methods=["GET"])
def export_batch_analytics(
	batch: str, file_format: str = "xlsx", from_date: str | None = None, to_date: str | None = None
) -> None:
	"""The batch's analytics for students who enrolled between the dates, as an Excel or PDF download."""
	context = _batch_dashboard_context(batch)
	file_format = _validate_file_format(file_format)
	window = _validate_time_frame(from_date, to_date)
	send_analytics(_batch_analytics(context, window), file_format)


@frappe.whitelist(methods=["GET"])
def get_batch_analytics_report(batch: str, from_date: str | None = None, to_date: str | None = None) -> str:
	"""The batch's analytics report as HTML, for the browser to draw as an image."""
	context = _batch_dashboard_context(batch)
	window = _validate_time_frame(from_date, to_date)
	return report_html(_batch_analytics(context, window), IMAGE_STUDENTS)


@frappe.whitelist(methods=["GET"])
def get_batch_analytics_preview(
	batch: str, file_format: str = "xlsx", from_date: str | None = None, to_date: str | None = None
) -> dict:
	"""What exporting the batch's analytics in this format would hold, with the students capped."""
	context = _batch_dashboard_context(batch)
	file_format = _validate_file_format(file_format, ANALYTICS_PREVIEW_FORMATS)
	window = _validate_time_frame(from_date, to_date)
	return report_preview(_batch_analytics(context, window), file_format)


def _batch_analytics(context: frappe._dict, window: tuple) -> frappe._dict:
	"""The students who enrolled in the window, their headline numbers, how far they got and
	which classes they joined."""
	query, fields, Enrollment = _batch_students_query(context, None, None)
	query = _enrolled_within(query, Enrollment, window)
	found = _newest_first(query.select(*fields), Enrollment).run(as_dict=True)
	rows = [_batch_student_row(row, context, {}) for row in found]
	enrolled = len(rows)
	courses = len(context.courses)
	state = context.timeline["state"]

	def finished(row: frappe._dict) -> bool:
		return bool(row.certificate) or bool(courses and cint(row.courses_completed) >= courses)

	completed = sum(1 for row in found if finished(row))
	certified = sum(1 for row in found if row.certificate)
	if state == "ended":
		progress_kpis = (
			(_("Completed"), _percent(completed, enrolled), "%"),
			(_("Incomplete"), sum(1 for row in rows if not row["on_track"]), ""),
		)
	else:
		on_track = sum(1 for row in rows if row["on_track"])
		progress_kpis = (
			(_("On track"), None if state == "upcoming" else _percent(on_track, enrolled), "%"),
			(_("At risk"), sum(1 for row in rows if row["at_risk"]), ""),
		)
	track_labels = _batch_track_labels()
	evaluation_labels = _evaluation_labels()
	contact, contact_label = _contact_column()
	return _analytics_report(
		kind_label=_("Batch analytics"),
		name=context.name,
		title=frappe.db.get_value("LMS Batch", context.name, "title") or context.name,
		window=window,
		enrolled=enrolled,
		kpis=((_("Students"), enrolled, ""), *progress_kpis, (_("Certified"), certified, "")),
		funnel=(
			(_("Enrolled"), enrolled),
			(_("Started"), sum(1 for row in found if row.certificate or flt(row.progress_total) > 0)),
			(_("Completed"), completed),
			(
				_("Evaluation requested"),
				sum(
					1
					for row in found
					if row.certificate
					or (finished(row) and (row.requested_on or row.scheduled or row.passed or row.failed))
				),
			),
			(_("Certified"), certified),
		),
		classes=_cohort_class_attendance(context, window, enrolled),
		sheet_header=_batch_sheet_header(contact_label),
		sheet_rows=[_batch_sheet_row(row, contact) for row in rows],
		table_header=[
			_("Name"),
			contact_label,
			_("Progress"),
			_("Courses"),
			_("Classes"),
			_("Evaluation"),
			_("Status"),
			_("Last active"),
		],
		table_rows=[
			[
				row["member_name"],
				row[contact],
				f"{flt(row['progress'], 0):g}%",
				f"{row['courses_completed']}/{row['total_courses']}",
				f"{row['attended']}/{row['held']}",
				evaluation_labels[row["evaluation"]["status"]],
				track_labels[row["track"]],
				_report_date(row["last_active"]),
			]
			for row in rows
		],
	)


def _cohort_class_attendance(context: frappe._dict, window: tuple, enrolled: int) -> list[dict]:
	"""How many of the window's students joined each held class."""
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	query = (
		frappe.qb.from_(Participant)
		.join(Enrollment)
		.on((Enrollment.member == Participant.member) & batch_learners(context.name))
		.select(Participant.live_class, fn.Count(Participant.member).distinct())
		.where(_isin(Participant.live_class, context.held))
		.groupby(Participant.live_class)
	)
	attended = dict(_enrolled_within(query, Enrollment, window).run())
	return [
		{
			"title": row.title,
			"date": _report_date(row.date),
			"attended": cint(attended.get(row.name)),
			"percent": _percent(attended.get(row.name), enrolled),
		}
		for row in context.classes
		if row.name in context.held
	]


def _batch_sheet_header(contact_label: str) -> list[str]:
	return [
		_("Name"),
		contact_label,
		_("Progress (%)"),
		_("Courses completed"),
		_("Total courses"),
		_("On track"),
		_("At risk"),
		_("Classes attended"),
		_("Classes held"),
		_("Assessments passed"),
		_("Total assessments"),
		_("Evaluation"),
		_("Payment status"),
		_("Amount"),
		_("Currency"),
		_("Last active"),
		_("Enrolled on"),
		_("Certificate"),
	]


def _evaluation_labels() -> dict:
	return {
		"not_requested": _("Not requested"),
		"scheduled": _("Scheduled"),
		"passed": _("Passed"),
		"failed": _("Failed"),
	}


def _batch_track_labels() -> dict:
	return {
		"completed": _("Completed"),
		"at_risk": _("At risk"),
		"not_started": _("Not started"),
		"on_track": _("On track"),
		"behind": _("Behind"),
	}


def _batch_sheet_row(row: dict, contact: str) -> list:
	return [
		row["member_name"],
		row[contact],
		row["progress"],
		row["courses_completed"],
		row["total_courses"],
		_("Yes") if row["on_track"] else _("No"),
		_("Yes") if row["at_risk"] else _("No"),
		row["attended"],
		row["held"],
		row["assessments_passed"],
		row["total_assessments"],
		_evaluation_labels()[row["evaluation"]["status"]],
		_payment_labels()[row["payment_status"]],
		row["amount"],
		row["currency"],
		_sheet_datetime(row["last_active"]),
		_sheet_datetime(row["enrolled_on"]),
		row["certificate"],
	]
