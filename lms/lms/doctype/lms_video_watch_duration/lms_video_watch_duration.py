# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import math
import re
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, now_datetime, time_diff_in_seconds

from lms.lms.access.course import course_record_has_permission, course_record_query_conditions
from lms.lms.access.lesson import can_access_lesson
from lms.lms.learner_methods import allow_learners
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


MAX_VIDEOS = 20
# Players offer up to 2x; the slack covers a tick that lands late.
MAX_PLAYBACK_RATE = 4
TICK_SLACK_SECONDS = 10


@allow_learners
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
		"LMS Enrollment",
		{"course": get_lesson_course(lesson), "member": member},
		["name", "creation"],
		as_dict=True,
		for_update=True,
	)
	if not enrollment:
		return
	# Each item is a dict: the `list[dict]` annotation refuses anything else.
	if len(videos) > MAX_VIDEOS:
		frappe.throw(_("Send at most {0} videos.").format(MAX_VIDEOS))
	text = get_lesson_text(lesson)
	for video in videos:
		if is_in_lesson(video.get("source"), text):
			record_watch_time(lesson, member, video, enrollment.creation)


def get_lesson_text(lesson: str) -> str:
	rows = frappe.get_all("Course Lesson", {"name": lesson}, ["content", "body", "youtube"], as_list=True)
	return " ".join(str(field) for row in rows for field in row if field)


YOUTUBE_HOSTS = {
	"youtube.com",
	"www.youtube.com",
	"m.youtube.com",
	"youtube-nocookie.com",
	"www.youtube-nocookie.com",
}
VIMEO_HOSTS = {"vimeo.com", "player.vimeo.com", "www.vimeo.com"}


def is_in_lesson(source: str | None, text: str) -> bool:
	"""Whether `source`, as a player reports it, is exactly one of the lesson's videos: a YouTube or
	Vimeo video ID the lesson holds, or a file path the lesson holds, served from this site. Any
	other host or extra query text is refused, so one video can't be recorded under many sources."""
	if not isinstance(source, str) or not source:
		return False
	parts = urlparse(source)
	host, path = (parts.hostname or "").lower(), parts.path.rstrip("/")
	query = parse_qs(parts.query)
	if host in YOUTUBE_HOSTS or host == "youtu.be":
		video_id = query.get("v", [""])[0] if path == "/watch" else path.rsplit("/", 1)[-1]
		return set(query) <= {"v"} and _holds_token(video_id, text)
	if host in VIMEO_HOSTS:
		return not parts.query and _holds_token(path.rsplit("/", 1)[-1], text)
	if parts.query or parts.fragment or (parts.netloc and parts.netloc not in _site_hosts()):
		return False
	return len(path) > 1 and re.search(re.escape(path) + r"(?![\w./-])", text) is not None


def _holds_token(token: str, text: str) -> bool:
	return len(token) >= 6 and re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", text) is not None


def _site_hosts() -> set[str]:
	request = getattr(frappe.local, "request", None)
	return {urlparse(frappe.utils.get_url()).netloc, *([request.host] if request else [])}


def record_watch_time(lesson: str, member: str, video: dict, enrolled_on: datetime) -> None:
	"""Store the player's position, no further than the video is long nor than playing since the
	last save (or the enrollment) could have reached.

	shortcut: `duration` is also the browser's, so a forged short one still ends the video; a
	server-known length would close that."""
	watch_time, duration = _seconds(video.get("watch_time")), _seconds(video.get("duration") or 0)
	filters = {"lesson": lesson, "member": member, "source": video.get("source")}
	row = frappe.db.get_value(
		"LMS Video Watch Duration",
		filters,
		["name", "watch_time", "duration", "modified"],
		as_dict=True,
		for_update=True,
	)
	known_duration = duration or (row.duration if row else 0)
	reach = flt(row.watch_time if row else 0) + (
		time_diff_in_seconds(now_datetime(), row.modified if row else enrolled_on) * MAX_PLAYBACK_RATE
		+ TICK_SLACK_SECONDS
	)
	watch_time = min(watch_time, reach, known_duration or watch_time)
	if not row:
		doc = frappe.get_doc(
			{"doctype": "LMS Video Watch Duration", **filters, "watch_time": watch_time, "duration": duration}
		)
		# nosemgrep: lms-unjustified-ignore-permissions - the caller's own row, after the lesson and enrollment checks above
		doc.insert(ignore_permissions=True)
		return
	# A player reports no duration before it loads, so 0 keeps the stored one.
	values = {
		"watch_time": min(max(watch_time, flt(row.watch_time)), known_duration or float("inf")),
		"duration": known_duration,
	}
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
