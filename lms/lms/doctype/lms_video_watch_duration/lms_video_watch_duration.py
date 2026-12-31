# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import re
from html import unescape
from urllib.parse import parse_qs, unquote, urlparse

import frappe
from frappe.model.document import Document

from lms.lms.utils import LESSON_PRIVATE_MEDIA_ENDPOINT, _readable_json

# More than any lesson page plays.
MAX_VIDEOS = 50
YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "www.youtube-nocookie.com", "youtu.be")
VIMEO_HOSTS = ("vimeo.com", "www.vimeo.com", "player.vimeo.com")
URL_END = r"(?![\w./?&=%#-])"
ID_END = r"(?![\w-])"


class LMSVideoWatchDuration(Document):
	pass


def get_lesson_text(lesson: str) -> str:
	"""The lesson fields that hold videos, as stored and with URL and HTML escapes undone."""
	fields = frappe.db.get_value("Course Lesson", lesson, ["content", "body", "youtube"]) or ()
	text = " ".join(_readable_json(field) for field in fields if field)
	return f"{text} {unescape(unquote(text))}"


def is_in_lesson(source: str | None, text: str) -> bool:
	"""Whether `source`, as a player reports it, is one of the videos in `text`: a YouTube or
	Vimeo ID, a file of this site, or any other video URL exactly as the lesson holds it."""
	if not isinstance(source, str) or not source.startswith(("/", "http://", "https://")):
		return False
	try:
		parts = urlparse(source)
	except ValueError:
		return False
	query = parse_qs(parts.query)
	path = parts.path.rstrip("/")
	if parts.hostname in YOUTUBE_HOSTS:
		video_id = query.get("v", [""])[0] if path == "/watch" else path.rsplit("/", 1)[-1]
		return set(query) <= {"v"} and _holds(video_id, text, ID_END)
	if parts.hostname in VIMEO_HOSTS:
		return not query and _holds(path.rsplit("/", 1)[-1], text, ID_END)
	if _holds(source, text) or _holds(unquote(source), text):
		return True
	if parts.netloc and parts.netloc not in _site_hosts():
		return False
	if path == LESSON_PRIVATE_MEDIA_ENDPOINT.split("?")[0]:
		return set(query) == {"file_url"} and _holds(query["file_url"][0], text)
	return not (parts.query or parts.fragment) and _holds(unquote(path), text)


def _holds(token: str, text: str, end: str = URL_END) -> bool:
	"""`token` as a whole: not a part of a longer URL, path or ID."""
	return len(token) >= 6 and bool(re.search(rf"(?<![\w-]){re.escape(token)}{end}", text))


def _site_hosts() -> set[str]:
	request = getattr(frappe.local, "request", None)
	return {urlparse(frappe.utils.get_url()).netloc, *([request.host] if request else [])}


def on_doctype_update():
	# Backs the (member, lesson, source) lookup in track_video_watch_duration.
	# Runs on every doctype sync (fresh install + re-sync), so new sites get the
	# index that the one-time patch only adds to existing sites. Idempotent.
	frappe.db.add_index("LMS Video Watch Duration", ["member", "lesson", "source"])
