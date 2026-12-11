# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import math

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from lms.lms.access.course import course_record_has_permission, course_record_query_conditions
from lms.lms.access.lesson import can_access_lesson
from lms.lms.lessons.completion import get_lesson_course


class LMSVideoWatchDuration(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		chapter: DF.Link | None
		course: DF.Link | None
		duration: DF.Float
		lesson: DF.Link
		member: DF.Link
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
		member_username: DF.Data | None
		source: DF.Data
		watch_time: DF.Data
	# end: auto-generated types

	pass


@frappe.whitelist(methods=["POST"])
def track_video_watch_duration(lesson: str, videos: list[dict]) -> None:
	"""Record how far the caller, enrolled in the lesson's course, has watched each video of
	`lesson`. Each video is {source, watch_time, duration}, in seconds; recorded times only grow.
	Records nothing while LMS Settings has video watch tracking off."""
	if not cint(frappe.get_cached_value("LMS Settings", None, "track_video_watch_time")):
		return
	if not can_access_lesson(lesson):
		frappe.throw(_("You do not have access to this lesson."), frappe.PermissionError)
	member = frappe.session.user
	# Locked first, so two ticks for one learner run in turn and the second finds the first's row.
	enrollment = frappe.db.get_value(
		"LMS Enrollment", {"course": get_lesson_course(lesson), "member": member}, "name", for_update=True
	)
	if not enrollment:
		return
	for video in videos:
		record_watch_time(lesson, member, video)


def record_watch_time(lesson: str, member: str, video: dict) -> None:
	watch_time, duration = _seconds(video.get("watch_time")), _seconds(video.get("duration") or 0)
	filters = {"lesson": lesson, "member": member, "source": video.get("source")}
	row = frappe.db.get_value(
		"LMS Video Watch Duration", filters, ["name", "watch_time", "duration"], as_dict=True, for_update=True
	)
	if not row:
		doc = frappe.get_doc(
			{"doctype": "LMS Video Watch Duration", **filters, "watch_time": watch_time, "duration": duration}
		)
		# nosemgrep: lms-unjustified-ignore-permissions - the caller's own row, after the lesson and enrollment checks above
		doc.insert(ignore_permissions=True)
		return
	# A player reports no duration before it loads, so 0 keeps the stored one.
	values = {"watch_time": max(watch_time, flt(row.watch_time)), "duration": duration or row.duration}
	if values != {"watch_time": flt(row.watch_time), "duration": row.duration}:
		frappe.db.set_value("LMS Video Watch Duration", row.name, values)


def _seconds(value: int | str) -> float:
	"""A finite, non-negative number of seconds."""
	try:
		seconds = float(value)
	except (TypeError, ValueError):
		seconds = -1.0
	if not math.isfinite(seconds) or seconds < 0:
		frappe.throw(_("Watch time and duration must be a number of seconds."))
	return seconds


def on_doctype_update() -> None:
	# Backs the (member, lesson, source) lookup in track_video_watch_duration.
	# Runs on every doctype sync (fresh install + re-sync), so new sites get the
	# index that the one-time patch only adds to existing sites. Idempotent.
	frappe.db.add_index("LMS Video Watch Duration", ["member", "lesson", "source"])


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return course_record_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return course_record_query_conditions(user, "LMS Video Watch Duration")
