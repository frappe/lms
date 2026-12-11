import frappe
from frappe.utils import get_system_timezone


def execute() -> None:
	"""A course with evaluation on needs a timezone to show its slots in. Give the
	courses that have none the system timezone, which they were shown in so far."""
	frappe.db.set_value(
		"LMS Course",
		{"evaluation": 1, "timezone": ("is", "not set")},
		"timezone",
		get_system_timezone(),
		update_modified=False,
	)
