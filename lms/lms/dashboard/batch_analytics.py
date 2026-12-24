"""The batch analytics report: the students who enrolled in a window, how far they got and which classes they joined."""

import frappe
from frappe import _
from frappe.utils import cint, flt
from pypika import functions as fn

from lms.lms.dashboard.batch_context import isin
from lms.lms.dashboard.batch_members import batch_student_row, batch_students_query
from lms.lms.dashboard.common import contact_column, newest_first, percent
from lms.lms.dashboard.report import (
	Column,
	analytics_report,
	enrolled_within,
	payment_sheet_columns,
	report_date,
)
from lms.lms.student_view import batch_learners


def batch_analytics(context: frappe._dict, window: tuple) -> frappe._dict:
	"""The students who enrolled in the window, their headline numbers, how far they got and
	which classes they joined."""
	query, fields, Enrollment = batch_students_query(context, None, None)
	query = enrolled_within(query, Enrollment, window)
	found = newest_first(query.select(*fields), Enrollment).run(as_dict=True)
	rows = [batch_student_row(row, context, {}) for row in found]
	enrolled = len(rows)
	contact, contact_label = contact_column()
	return analytics_report(
		kind_label=_("Batch analytics"),
		name=context.name,
		title=frappe.db.get_value("LMS Batch", context.name, "title") or context.name,
		window=window,
		enrolled=enrolled,
		kpis=batch_kpis(context.timeline["state"], found, rows, len(context.courses)),
		funnel=batch_funnel(found, len(context.courses)),
		classes=cohort_class_attendance(context, window, enrolled),
		rows=rows,
		sheet=batch_sheet_columns(contact, contact_label),
		table=batch_table_columns(contact, contact_label),
	)


def has_finished(row: frappe._dict, courses: int) -> bool:
	return bool(row.certificate) or bool(courses and cint(row.courses_completed) >= courses)


def batch_kpis(state: str, found: list, rows: list[dict], courses: int) -> tuple:
	enrolled = len(rows)
	completed = sum(1 for row in found if has_finished(row, courses))
	if state == "ended":
		progress = (
			(_("Completed"), percent(completed, enrolled), "%"),
			(_("Incomplete"), sum(1 for row in rows if not row["on_track"]), ""),
		)
	else:
		on_track = sum(1 for row in rows if row["on_track"])
		progress = (
			(_("On track"), None if state == "upcoming" else percent(on_track, enrolled), "%"),
			(_("At risk"), sum(1 for row in rows if row["at_risk"]), ""),
		)
	return (
		(_("Students"), enrolled, ""),
		*progress,
		(_("Certified"), sum(1 for row in found if row.certificate), ""),
	)


def batch_funnel(found: list, courses: int) -> tuple[tuple[str, int], ...]:
	def evaluated(row: frappe._dict) -> bool:
		return bool(
			row.certificate
			or (
				has_finished(row, courses) and (row.requested_on or row.scheduled or row.passed or row.failed)
			)
		)

	return (
		(_("Enrolled"), len(found)),
		(_("Started"), sum(1 for row in found if row.certificate or flt(row.progress_total) > 0)),
		(_("Completed"), sum(1 for row in found if has_finished(row, courses))),
		(_("Evaluation requested"), sum(1 for row in found if evaluated(row))),
		(_("Certified"), sum(1 for row in found if row.certificate)),
	)


def cohort_class_attendance(context: frappe._dict, window: tuple, enrolled: int) -> list[dict]:
	"""How many of the window's students joined each held class."""
	Participant = frappe.qb.DocType("LMS Live Class Participant")
	Enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	query = (
		frappe.qb.from_(Participant)
		.join(Enrollment)
		.on((Enrollment.member == Participant.member) & batch_learners(context.name))
		.select(Participant.live_class, fn.Count(Participant.member).distinct())
		.where(isin(Participant.live_class, context.held))
		.groupby(Participant.live_class)
	)
	attended = dict(enrolled_within(query, Enrollment, window).run())
	return [
		{
			"title": row.title,
			"date": report_date(row.date),
			"attended": cint(attended.get(row.name)),
			"percent": percent(attended.get(row.name), enrolled),
		}
		for row in context.classes
		if row.name in context.held
	]


def evaluation_labels() -> dict:
	return {
		"not_requested": _("Not requested"),
		"scheduled": _("Scheduled"),
		"passed": _("Passed"),
		"failed": _("Failed"),
	}


def batch_track_labels() -> dict:
	return {
		"completed": _("Completed"),
		"at_risk": _("At risk"),
		"not_started": _("Not started"),
		"on_track": _("On track"),
		"behind": _("Behind"),
	}


def batch_sheet_columns(contact: str, contact_label: str) -> list[Column]:
	return [
		(_("Name"), "member_name"),
		(contact_label, contact),
		(_("Progress (%)"), "progress"),
		(_("Courses completed"), "courses_completed"),
		(_("Total courses"), "total_courses"),
		(_("On track"), lambda row: _("Yes") if row["on_track"] else _("No")),
		(_("At risk"), lambda row: _("Yes") if row["at_risk"] else _("No")),
		(_("Classes attended"), "attended"),
		(_("Classes held"), "held"),
		(_("Assessments passed"), "assessments_passed"),
		(_("Total assessments"), "total_assessments"),
		(_("Evaluation"), lambda row: evaluation_labels()[row["evaluation"]["status"]]),
		*payment_sheet_columns(),
	]


def batch_table_columns(contact: str, contact_label: str) -> list[Column]:
	return [
		(_("Name"), "member_name"),
		(contact_label, contact),
		(_("Progress"), lambda row: f"{flt(row['progress'], 0):g}%"),
		(_("Courses"), lambda row: f"{row['courses_completed']}/{row['total_courses']}"),
		(_("Classes"), lambda row: f"{row['attended']}/{row['held']}"),
		(_("Evaluation"), lambda row: evaluation_labels()[row["evaluation"]["status"]]),
		(_("Status"), lambda row: batch_track_labels()[row["track"]]),
		(_("Last active"), lambda row: report_date(row["last_active"])),
	]
