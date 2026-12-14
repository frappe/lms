# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""The course and batch dashboards' analytics export: one report, rendered as Excel, PDF or HTML."""

import re
from io import BytesIO

import frappe
import xlsxwriter
from frappe import _
from frappe.utils.jinja_globals import is_rtl
from frappe.utils.pdf import get_pdf
from frappe.utils.xlsxutils import handle_html, make_xlsx

REPORT_TEMPLATE = "lms/templates/analytics_report.html"
# A cell starting with one of these is run as a formula by spreadsheet apps.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
SHEET_COLUMN_WIDTH = 18
# The image is one tall picture, so it shows the newest students and points to the files for the rest.
IMAGE_STUDENTS = 60
PREVIEW_STUDENTS = 25
# Bytes of a file with no students, and of each student in it.
FILE_SIZES = {"xlsx": (6_700, 65), "pdf": (40_000, 105), "png": (200_000, 10_000)}


def send_analytics(report: frappe._dict, file_format: str) -> None:
	"""Answer the request with the report as `<name>-analytics.<xlsx|pdf>`."""
	filename = f"{re.sub(r'[^A-Za-z0-9_-]+', '-', report.name)}-analytics.{file_format}"
	frappe.response.filename = filename
	if file_format == "pdf":
		frappe.response.filecontent = report_pdf(report)
		frappe.response.type = "pdf"
	else:
		frappe.response.filecontent = report_xlsx(report)
		frappe.response.type = "binary"


def report_sheets(report: frappe._dict, max_students: int | None = None) -> list[dict]:
	"""The workbook's sheets: the headline numbers, a row per student, then a row per lesson or class."""
	students = report.sheet_rows if max_students is None else report.sheet_rows[:max_students]
	summary = [
		[report.title],
		[_("Time frame"), report.time_frame],
		[_("Generated on"), report.generated_on],
		[],
		*([f"{kpi['label']} (%)" if kpi["suffix"] else kpi["label"], kpi["value"]] for kpi in report.kpis),
		[],
		[_("Completion funnel")],
		*([step["label"], step["count"]] for step in report.funnel),
	]
	sheets = [(_("Summary"), summary), (_("Students"), [report.sheet_header, *students])]
	if report.lessons is not None:
		rows = [[row["title"], row["completed"]] for row in report.lessons]
		sheets.append((_("Lessons"), [[_("Lesson"), _("Completed by")], *rows]))
	if report.classes is not None:
		rows = [[row["title"], row["date"], row["attended"]] for row in report.classes]
		sheets.append((_("Classes"), [[_("Class"), _("Date"), _("Attended")], *rows]))
	return [
		{"name": name, "rows": [[sheet_cell(cell) for cell in row] for row in rows]} for name, rows in sheets
	]


def report_xlsx(report: frappe._dict) -> bytes:
	content = BytesIO()
	workbook = xlsxwriter.Workbook(content, {"constant_memory": True})
	for sheet in report_sheets(report):
		widths = [SHEET_COLUMN_WIDTH] * max(len(row) for row in sheet["rows"])
		make_xlsx(sheet["rows"], sheet["name"], wb=workbook, column_widths=widths)
	workbook.close()
	return content.getvalue()


def report_pdf(report: frappe._dict) -> bytes:
	html = (
		f'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>{report_html(report)}</body></html>'
	)
	return get_pdf(html, {"page-size": "A4", "orientation": "Portrait"})


def report_html(
	report: frappe._dict,
	max_students: int | None = None,
	hidden_note: str | None = None,
	show_lessons: bool = True,
) -> str:
	"""The report as one self-contained, inline-styled element: wkhtmltopdf and an SVG image both draw it.

	`hidden_note` replaces the line under a capped student table; `{0}` is how many it left out."""
	rows = report.table_rows if max_students is None else report.table_rows[:max_students]
	hidden_rows = len(report.table_rows) - len(rows)
	note = hidden_note or _("And {0} more. Export as Excel or PDF for every student.")
	return frappe.render_template(  # nosemgrep: frappe-ssti - a fixed template file of this app
		REPORT_TEMPLATE,
		{
			"report": report,
			"rows": rows,
			"lessons": report.lessons if show_lessons else None,
			"hidden_note": note.format(hidden_rows) if hidden_rows else "",
			"rtl": is_rtl(),
		},
	)


def report_image_html(report: frappe._dict) -> str:
	"""The report the browser draws as one picture: too many lessons would push the students off it."""
	return report_html(report, IMAGE_STUDENTS, show_lessons=False)


def report_preview(report: frappe._dict, file_format: str) -> dict:
	"""What the export holds, capped so that a large course is still a small reply."""
	students = len(report.table_rows)
	shown = min(students, IMAGE_STUDENTS if file_format == "png" else PREVIEW_STUDENTS)
	preview = {
		"students": students,
		"shown": shown,
		"size": estimated_size(file_format, students),
		"html": None,
		"sheets": None,
	}
	if file_format == "png":
		preview["html"] = report_image_html(report)
	elif file_format == "pdf":
		preview["html"] = report_html(report, PREVIEW_STUDENTS, _("And {0} more in the PDF."))
	else:
		# The cells as make_xlsx writes them, so a name holding markup reads the same in both.
		preview["sheets"] = [
			{
				"name": sheet["name"],
				"rows": [
					[handle_html(cell) if isinstance(cell, str) else cell for cell in row]
					for row in sheet["rows"]
				],
			}
			for sheet in report_sheets(report, PREVIEW_STUDENTS)
		]
	return preview


def estimated_size(file_format: str, students: int) -> int:
	"""Roughly how many bytes the file will be: making it just to measure it would be slow."""
	base, per_student = FILE_SIZES[file_format]
	if file_format == "png":
		students = min(students, IMAGE_STUDENTS)
	return base + per_student * students


def sheet_cell(value: float | str | None) -> float | str:
	if value is None:
		return ""
	if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
		return f"'{value}"
	return value
