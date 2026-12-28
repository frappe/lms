"""Storing a proctored quiz's violations and their screenshots, and listing them for staff."""

import os
from binascii import Error as BinasciiError
from typing import TypedDict

import frappe
from frappe import _
from frappe.core.doctype.file.utils import get_random_filename
from frappe.utils import now_datetime
from frappe.utils.file_manager import safe_b64decode

from lms.lms.access.submission import can_review_submission
from lms.lms.learner_methods import allow_learners

# Quiz answers may embed inline images as data: URIs. Only raster image types are
# permitted. A data: URI with an active-document extension (.xhtml, .xsl, .html,
# .js, …) would otherwise be written to the public /files/ dir and served inline,
# enabling stored XSS on the LMS origin. SVG is excluded (script-bearing).
ALLOWED_DATAURL_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp"}


MAX_VIOLATION_FRAME_BYTES = 250 * 1024


# Per attempt, not per event: an attempt that trips two hundred times does not need two
# hundred stills to show what happened.
MAX_VIOLATION_FRAMES = 40


def _save_violation_events(submission_name: str, events: list[dict]) -> None:
	"""Best effort. The graded submission is already saved and carries the headline
	violation_count, so losing the detail log must not fail the learner's submission."""
	if not events:
		return

	user = frappe.session.user
	now = now_datetime()
	# Names are ours to choose, so they are kept: the camera stills are attached to these
	# rows afterwards, and bulk_insert hands nothing back to attach them to.
	names = [frappe.generate_hash(length=10) for _ in events]
	rows = [
		(
			name,
			now,  # creation
			now,  # modified
			user,  # modified_by
			user,  # owner
			0,  # docstatus
			0,  # idx
			submission_name,  # quiz_submission
			event["event_type"],
			event["severity"],
			event["timestamp"],
		)
		for name, event in zip(names, events, strict=True)
	]
	try:
		frappe.db.bulk_insert(
			"LMS Quiz Violation Log",
			fields=[
				"name",
				"creation",
				"modified",
				"modified_by",
				"owner",
				"docstatus",
				"idx",
				"quiz_submission",
				"event_type",
				"severity",
				"timestamp",
			],
			values=rows,
		)
	except Exception:
		frappe.log_error(title=f"Could not save quiz violation events for {submission_name}")
		return

	_attach_violation_frames(names, events)


def _attach_violation_frames(names: list[str], events: list[dict]) -> None:
	"""Store each camera still as a private File hung off its own log row, so a frame is
	reachable only through the row it belongs to and inherits that row's audience.

	Best effort for the same reason as the log itself: a frame that will not decode is not
	worth failing a graded submission over."""
	saved = 0
	for name, event in zip(names, events, strict=True):
		if saved >= MAX_VIOLATION_FRAMES:
			break
		if not event.get("frame"):
			continue
		try:
			if _save_violation_frame(name, event["frame"]):
				saved += 1
		except Exception:
			frappe.log_error(title=f"Could not save proctoring frame for {name}")


def _save_violation_frame(log_name: str, data_url: str) -> bool:
	"""Decode one data: URI onto a private File attached to log_name. Returns whether it
	was stored."""
	headers, separator, content = data_url.partition(",")
	if not separator or not content:
		return False

	mimetype = headers.split("data:", 1)[1].split(";", 1)[0]
	if not mimetype.lower().startswith("image/"):
		return False

	try:
		decoded = safe_b64decode(content.encode("utf-8"))
	except BinasciiError:
		return False
	if not decoded or len(decoded) > MAX_VIOLATION_FRAME_BYTES:
		return False

	filename = get_random_filename(content_type=mimetype)
	# Same allowlist the answer images use: an active-document extension here would be
	# written under /files/ and served inline.
	if os.path.splitext(filename)[1].lower() not in ALLOWED_DATAURL_IMAGE_EXTENSIONS:
		return False

	# The learner is writing evidence against their own attempt: File checks write on the
	# doctype it is attached to, and a student holds nothing on LMS Quiz Violation Log; its
	# reviewers only read it. Without the bypass the attachment fails for exactly the
	# person it is meant to record. The row it hangs off was created by this same call chain a
	# moment earlier, and the frame reaches nobody the row does not.
	# nosemgrep: lms-unjustified-ignore-permissions - proctoring evidence written by the learner it records
	frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"content": decoded,
			"decode": False,
			"is_private": 1,
			"attached_to_doctype": "LMS Quiz Violation Log",
			"attached_to_name": log_name,
		}
	).insert(ignore_permissions=True)
	return True


class ViolationLogRow(TypedDict):
	name: str
	event_type: str
	severity: str
	timestamp: str | None
	frame: str | None


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_quiz_violation_logs(submission: str) -> list[ViolationLogRow]:
	"""A quiz submission's proctoring log with each event's camera frame. For the learner
	who took it, and its reviewers."""
	stored = frappe.db.get_value(
		"LMS Quiz Submission", submission, ["member", "quiz", "course", "batch"], as_dict=True
	)
	if not stored:
		frappe.throw(_("Invalid submission."), frappe.ValidationError)
	query = {
		"filters": {"quiz_submission": submission},
		"fields": ["name", "event_type", "severity", "timestamp"],
		"order_by": "timestamp asc",
	}
	if stored.member == frappe.session.user:
		# The learner reads their own log; they hold no DocPerm on it (learner_access.py).
		# nosemgrep: lms-unjustified-ignore-permissions - the caller is the submission's own member
		logs = frappe.get_all("LMS Quiz Violation Log", **query)
	else:
		frappe.has_permission("LMS Quiz Violation Log", "read", throw=True)
		if not can_review_submission("LMS Quiz Submission", stored):
			frappe.throw(_("Insufficient Permission"), frappe.PermissionError)
		logs = frappe.get_list("LMS Quiz Violation Log", **query)
	_attach_frame_urls(logs)
	return logs


def _attach_frame_urls(logs: list[dict]) -> None:
	"""Fold each row's camera still onto the row, in one query. Every row given was read
	through get_list, so its frame is the caller's to see."""
	if not logs:
		return

	# nosemgrep: lms-unjustified-ignore-permissions - the rows these hang off were authorised above
	frames = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": "LMS Quiz Violation Log",
			"attached_to_name": ("in", [log["name"] for log in logs]),
		},
		fields=["attached_to_name", "file_url"],
		ignore_permissions=True,
	)
	by_log = {frame["attached_to_name"]: frame["file_url"] for frame in frames}
	for log in logs:
		log["frame"] = by_log.get(log["name"])
