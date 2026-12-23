"""The analytics endpoints of a course or a batch: preview, print and export."""

from collections.abc import Callable
from functools import partial

import frappe
from frappe import _

from lms.lms.analytics_report import report_image_html, report_preview, send_analytics
from lms.lms.dashboard.batch_analytics import batch_analytics
from lms.lms.dashboard.batch_context import batch_dashboard_context
from lms.lms.dashboard.course_analytics import course_analytics
from lms.lms.dashboard.course_members import check_dashboard_access
from lms.lms.dashboard.report import (
	ANALYTICS_PREVIEW_FORMATS,
	validate_file_format,
	validate_time_frame,
)


def analytics_builder(doctype: str, name: str) -> Callable[[tuple], frappe._dict]:
	"""What builds the analytics report of an `LMS Course` or `LMS Batch`, once the caller's
	access to its dashboard is checked."""
	if doctype == "LMS Course":
		check_dashboard_access(name)
		return partial(course_analytics, name)
	if doctype == "LMS Batch":
		return partial(batch_analytics, batch_dashboard_context(name))
	frappe.throw(
		_("Analytics are for an LMS Course or an LMS Batch, got {0}.").format(repr(doctype)),
		title=_("Invalid document type"),
	)


@frappe.whitelist(methods=["GET"])
def export_analytics(
	doctype: str,
	name: str,
	file_format: str = "xlsx",
	from_date: str | None = None,
	to_date: str | None = None,
) -> None:
	"""The analytics of the course or batch for students who enrolled between the dates, as an Excel or PDF download."""
	build = analytics_builder(doctype, name)
	file_format = validate_file_format(file_format)
	window = validate_time_frame(from_date, to_date)
	send_analytics(build(window), file_format)


@frappe.whitelist(methods=["GET"])
def get_analytics_report(
	doctype: str, name: str, from_date: str | None = None, to_date: str | None = None
) -> str:
	"""The analytics report of the course or batch as HTML, for the browser to draw as an image."""
	build = analytics_builder(doctype, name)
	window = validate_time_frame(from_date, to_date)
	return report_image_html(build(window))


@frappe.whitelist(methods=["GET"])
def get_analytics_preview(
	doctype: str,
	name: str,
	file_format: str = "xlsx",
	from_date: str | None = None,
	to_date: str | None = None,
) -> dict:
	"""What exporting the analytics of the course or batch in this format would hold, with the students capped."""
	build = analytics_builder(doctype, name)
	file_format = validate_file_format(file_format, ANALYTICS_PREVIEW_FORMATS)
	window = validate_time_frame(from_date, to_date)
	return report_preview(build(window), file_format)
