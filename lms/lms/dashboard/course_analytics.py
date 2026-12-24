"""The course analytics report: the students who enrolled in a window and how far they got."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, now_datetime
from pypika import functions as fn

from lms.lms.dashboard.common import contact_column, newest_first, percent
from lms.lms.dashboard.course_members import (
	ACTIVE_WINDOW_DAYS,
	course_lesson_names,
	course_student_row,
	course_students_query,
	get_scored_members,
)
from lms.lms.dashboard.report import (
	Column,
	analytics_report,
	enrolled_within,
	payment_sheet_columns,
	report_date,
)
from lms.lms.dashboard.results import course_lessons
from lms.lms.student_view import learner_condition


def course_report_rows(course: str, lessons: list[str], window: tuple) -> list[dict]:
	query, fields, Enrollment = course_students_query(course, lessons, None, None)
	query = enrolled_within(query, Enrollment, window)
	scored = get_scored_members(course)
	return [
		course_student_row(row, len(lessons), scored)
		for row in newest_first(query.select(*fields), Enrollment).run(as_dict=True)
	]


def course_analytics(course: str, window: tuple) -> frappe._dict:
	"""The students who enrolled in the window, their headline numbers and how far they got."""
	lessons = course_lesson_names(course)
	rows = course_report_rows(course, lessons, window)
	enrolled = len(rows)
	to_finish = max(len(lessons), 1)
	active_since = add_days(now_datetime(), -ACTIVE_WINDOW_DAYS)
	certified = sum(1 for row in rows if row["certificate"])
	finished = sum(1 for row in rows if row["stage"] in ("completed", "certified"))
	active = sum(1 for row in rows if row["last_active"] and get_datetime(row["last_active"]) >= active_since)
	contact, contact_label = contact_column()
	return analytics_report(
		kind_label=_("Course analytics"),
		name=course,
		title=frappe.db.get_value("LMS Course", course, "title") or course,
		window=window,
		enrolled=enrolled,
		kpis=(
			(_("Enrolled"), enrolled, ""),
			(_("Active (7 days)"), active, ""),
			(_("Completion rate"), percent(finished, enrolled), "%"),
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
		lessons=lesson_completions(course, window),
		rows=rows,
		sheet=course_sheet_columns(contact, contact_label, len(lessons)),
		table=course_table_columns(contact, contact_label),
	)


def lesson_completions(course: str, window: tuple) -> list[dict]:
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
	completed = dict(enrolled_within(query, Enrollment, window).run())
	return [
		{"title": row.lesson_title or row.lesson, "completed": cint(completed.get(row.lesson))}
		for row in course_lessons([course])
	]


def course_stage_labels() -> dict:
	return {
		"not_started": _("Not started"),
		"in_progress": _("In progress"),
		"completed": _("Completed"),
		"certified": _("Certified"),
	}


def course_sheet_columns(contact: str, contact_label: str, total_lessons: int) -> list[Column]:
	return [
		(_("Name"), "member_name"),
		(contact_label, contact),
		(_("Stage"), lambda row: course_stage_labels()[row["stage"]]),
		(_("Lessons completed"), "lessons_completed"),
		(_("Total lessons"), lambda row: total_lessons),
		(_("Progress (%)"), lambda row: flt(row["progress"], 2)),
		*payment_sheet_columns(),
	]


def course_table_columns(contact: str, contact_label: str) -> list[Column]:
	return [
		(_("Name"), "member_name"),
		(contact_label, contact),
		(_("Stage"), lambda row: course_stage_labels()[row["stage"]]),
		(_("Progress"), lambda row: f"{flt(row['progress'], 0):g}%"),
		(_("Last active"), lambda row: report_date(row["last_active"])),
		(_("Enrolled on"), lambda row: report_date(row["enrolled_on"])),
	]
