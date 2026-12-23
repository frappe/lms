# Copyright (c) 2013, FOSS United and contributors
# License: MIT. See LICENSE

import frappe
from frappe import _
from frappe.utils import cint


def execute(filters: dict | None = None) -> tuple[list[dict], list[dict], list, dict | None]:
	columns, data = [], []
	columns = get_columns()
	data = get_data(filters)
	charts = get_charts(data)
	return columns, data, [], charts


def get_data(filters: dict | None = None) -> list[dict]:
	enrollment = frappe.qb.DocType("LMS Enrollment")
	course = frappe.qb.DocType("LMS Course")
	query = (
		frappe.qb.from_(enrollment)
		.left_join(course)
		.on(course.name == enrollment.course)
		.select(
			enrollment.course,
			course.title.as_("course_name"),
			enrollment.member,
			enrollment.member_name,
			enrollment.progress,
		)
		.orderby(enrollment.course)
	)
	if filters and filters.get("course"):
		query = query.where(enrollment.course == filters.get("course"))

	return [frappe._dict(row, progress=cint(row.progress)) for row in query.run(as_dict=True)]


def get_columns() -> list[dict]:
	return [
		{
			"fieldname": "course",
			"fieldtype": "Link",
			"label": _("Course"),
			"options": "LMS Course",
			"width": 200,
		},
		{
			"fieldname": "course_name",
			"fieldtype": "Data",
			"label": _("Course Name"),
			"width": 300,
		},
		{
			"fieldname": "member",
			"fieldtype": "Link",
			"label": _("Member"),
			"options": "User",
			"width": 200,
		},
		{
			"fieldname": "member_name",
			"fieldtype": "Data",
			"label": _("Member Name"),
			"width": 150,
		},
		{
			"fieldname": "progress",
			"fieldtype": "Data",
			"label": _("Progress (%)"),
			"width": 120,
		},
	]


def get_charts(data: object) -> dict | None:
	if not data:
		return None

	completed = 0
	less_than_hundred = 0
	less_than_seventy_one = 0
	less_than_forty_one = 0
	less_than_eleven = 0

	for row in data:
		if row.progress == 100:
			completed += 1
		elif row.progress < 100 and row.progress > 70:
			less_than_hundred += 1
		elif row.progress < 71 and row.progress > 40:
			less_than_seventy_one += 1
		elif row.progress < 41 and row.progress > 10:
			less_than_forty_one += 1
		elif row.progress < 11:
			less_than_eleven += 1

	charts = {
		"data": {
			"labels": ["0-10", "11-40", "41-70", "71-99", "100"],
			"datasets": [
				{
					"name": "Progress (%)",
					"values": [
						less_than_eleven,
						less_than_forty_one,
						less_than_seventy_one,
						less_than_hundred,
						completed,
					],
				}
			],
		},
		"type": "pie",
		"colors": ["#ff0e0e", "#ff9966", "#ffcc00", "#99cc33", "#339900"],
	}
	return charts
