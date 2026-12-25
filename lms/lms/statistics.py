"""Site-wide numbers for the Statistics page."""

import datetime
import json

import frappe
from frappe import _
from frappe.desk.doctype.dashboard_chart.dashboard_chart import get_result
from frappe.query_builder.functions import Count, Date, Sum
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, add_months, date_diff, get_datetime, getdate
from frappe.utils.dateutils import get_period_ending

from lms.lms.utils import guest_access_required

STATISTICS_CHARTS = ("New Signups", "Course Enrollments", "Certification")


CHART_TIMEGRAINS = ("Daily", "Weekly", "Monthly", "Quarterly", "Yearly")


MAX_CHART_PERIODS = 366
MAX_CHART_DAYS = 3660


# nosemgrep: security.guest-whitelisted-method - site-wide counts of published courses, served to guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(list)
def get_chart_data(
	chart_name: str,
	timegrain: str = "Daily",
	from_date: str | None = None,
	to_date: str | None = None,
) -> list[dict]:
	"""One Statistics chart's counts per period between the two dates."""
	if not isinstance(chart_name, str) or chart_name not in STATISTICS_CHARTS:
		frappe.throw(_("This chart is not available."), frappe.PermissionError)

	if timegrain not in CHART_TIMEGRAINS:
		frappe.throw(_("Show the chart by day, week, month, quarter or year."))

	try:
		chart = frappe.get_doc("Dashboard Chart", chart_name)
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		frappe.throw(_("This chart is not available."), frappe.PermissionError)

	if not chart.is_public and not frappe.has_permission("Dashboard Chart", "read", doc=chart):
		frappe.throw(_("This chart is not available."), frappe.PermissionError)

	from_date, to_date = get_chart_date_range(from_date, to_date, timegrain)
	doctype = chart.document_type
	datefield = chart.based_on
	value_field = chart.value_based_on or "1"

	data = get_chart_rows(doctype, datefield, value_field, chart, from_date, to_date)
	result = get_result(data, timegrain, from_date, to_date, chart.chart_type)
	data = []
	for row in result:
		data.append(
			{
				"date": row[0],
				"count": row[1],
			}
		)
	return data


def get_chart_date_range(
	from_date: str | None, to_date: str | None, timegrain: str = "Daily"
) -> tuple[str, str]:
	if not from_date:
		from_date = add_months(getdate(), -1)
	if not to_date:
		to_date = getdate()

	try:
		from_date = get_datetime(from_date).strftime("%Y-%m-%d")
		to_date = get_datetime(to_date)
	except (ValueError, TypeError, OverflowError):
		frappe.throw(_("Enter the dates as YYYY-MM-DD."))

	days = date_diff(to_date, from_date)
	if days < 0:
		frappe.throw(_("Choose an end date on or after the start date."))
	# Each period in the range becomes a row, so a wide range means a slow, large response.
	if days > MAX_CHART_DAYS or count_chart_periods(from_date, to_date, timegrain) > MAX_CHART_PERIODS:
		frappe.throw(_("Choose a shorter date range, or show the chart by a longer period."))

	return from_date, to_date


def count_chart_periods(from_date: str, to_date: datetime.datetime, timegrain: str) -> int:
	"""The rows frappe's get_result makes for this range: one per period end, from the period
	holding from_date to the one holding to_date."""
	start = get_period_ending(from_date, timegrain)
	end = get_period_ending(to_date, timegrain)
	if timegrain in ("Daily", "Weekly"):
		return (end - start).days // (1 if timegrain == "Daily" else 7) + 1
	months = (end.year - start.year) * 12 + end.month - start.month
	return months // {"Monthly": 1, "Quarterly": 3, "Yearly": 12}[timegrain] + 1


def get_chart_filters(doctype: str, chart: object, datefield: str, from_date: str, to_date: str) -> list:
	return [
		[chart.document_type, "docstatus", "<", 2],
		*json.loads(chart.filters_json),
		[doctype, datefield, ">=", from_date],
		# The end date's own day counts too.
		[doctype, datefield, "<", add_days(getdate(to_date), 1)],
	]


def get_chart_rows(
	doctype: str, datefield: str, value_field: str, chart: object, from_date: str, to_date: str
) -> list[tuple]:
	"""One row per day, so a wide range does not send every record to Python."""
	table = frappe.qb.DocType(doctype)
	day = Date(table[datefield])
	value = table[value_field] if value_field != "1" else 1
	query = frappe.qb.get_query(
		doctype,
		fields=[day, Sum(value), Count("*")],
		filters=get_chart_filters(doctype, chart, datefield, from_date, to_date),
	)
	return query.groupby(day).orderby(day).run(as_list=True)


# nosemgrep: security.guest-whitelisted-method - site-wide counts of published courses, served to guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(list)
def get_course_completion_data() -> list[dict]:
	"""Learners' enrollments in published courses, completed and in progress."""
	filters = learner_enrollment_filters()
	all_membership = frappe.db.count("LMS Enrollment", filters)
	completed = frappe.db.count("LMS Enrollment", {**filters, "progress": 100})

	return [
		{"label": "Completed", "value": completed},
		{"label": "In Progress", "value": all_membership - completed},
	]


# nosemgrep: security.guest-whitelisted-method - site-wide counts, served to guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(dict)
def get_totals() -> dict:
	"""Learner enrollments and completions in published courses, live courses, users and certificates."""
	enrollments = learner_enrollment_filters()
	return {
		"enrollments": frappe.db.count("LMS Enrollment", enrollments),
		"completions": frappe.db.count("LMS Enrollment", {**enrollments, "progress": 100}),
		"courses": frappe.db.count("LMS Course", {"published": 1, "upcoming": 0}),
		"users": frappe.db.count("User", {"enabled": 1, "name": ["not in", ("Administrator", "Guest")]}),
		"certifications": frappe.db.count("LMS Certificate", {"published": 1}),
	}


def learner_enrollment_filters() -> dict:
	published = frappe.get_all("LMS Course", {"published": 1}, pluck="name")
	return {"course": ("in", published or [""]), "member_type": "Student"}
