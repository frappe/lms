"""Who joined a Zoom class."""

from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import add_days, cint, get_datetime, get_system_timezone, nowdate

from lms.lms.roles import get_user_by_email
from lms.lms.services.conferencing import ZoomService


def update_attendance() -> None:
	"""Hourly: record who joined the past week's Zoom classes that have no attendance yet.
	One class failing, as one not held yet does, leaves the others to be recorded."""
	classes = frappe.get_all(
		"LMS Live Class",
		{
			"uuid": ["is", "set"],
			"attendees": ["is", "not set"],
			"conferencing_provider": ["!=", "Google Meet"],
			"date": ["between", [add_days(nowdate(), -ATTENDANCE_DAYS), nowdate()]],
		},
		["name", "uuid", "zoom_account"],
	)
	for live_class in classes:
		frappe.db.savepoint("attendance")
		try:
			record_attendance(live_class)
		except Exception:
			frappe.db.rollback(save_point="attendance")
			frappe.log_error(title=f"Could not record the attendance of live class {live_class.name}")


# How long after a class its attendance is fetched. A class nobody joined stays at 0 and
# would otherwise be fetched every hour forever.
ATTENDANCE_DAYS = 7


def record_attendance(live_class: frappe._dict) -> None:
	participants = ZoomService(live_class.zoom_account).get_participants(live_class.uuid)
	for participant in participants:
		member = get_user_by_email(participant.get("user_email") or "")
		# A guest who joined with an address no user has is counted, not listed.
		if not member:
			continue
		doc = frappe.new_doc("LMS Live Class Participant")
		doc.live_class = live_class.name
		doc.member = member
		doc.joined_at = to_system_time(participant.get("join_time"))
		doc.left_at = to_system_time(participant.get("leave_time"))
		doc.duration = cint(participant.get("duration")) // 60
		doc.insert()
	frappe.db.set_value("LMS Live Class", live_class.name, "attendees", len(participants))


def to_system_time(utc: str | None) -> datetime | None:
	"""Zoom reports times in UTC; the database stores the site's own time, without an offset."""
	if not utc:
		return None
	return get_datetime(utc).astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
