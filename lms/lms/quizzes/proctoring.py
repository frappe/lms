"""Proctored quizzes: the violations a browser reports, and their screenshots."""

import datetime
import json

import frappe
from frappe import _
from frappe.utils import cint, convert_utc_to_system_timezone, get_datetime, now_datetime

VIOLATION_EVENT_TYPES = {
	"tab_switch",
	"no_face",
	"multiple_faces",
	"focus_loss",
	"camera_disconnect",
	"fullscreen_exit",
}


SUBMISSION_REASONS = {"manual", "timer_expired", "max_violations", "browser_closed", "left_page"}


# One attempt cannot plausibly produce more proctoring events than this; the rest is a flood.
MAX_VIOLATION_EVENTS = 500


# Proctoring frames are ~320px JPEGs, so a frame past this is not a frame. Held as a
# data: URI length because that is the form it arrives in, and rejecting it before the
# base64 is decoded is what keeps a hostile payload cheap.
MAX_VIOLATION_FRAME_CHARS = 400_000


def _parse_json_arg(raw: str, label: str) -> list:
	"""Parse a client-supplied JSON-string argument, raising a clean error (not a 500)."""
	try:
		return json.loads(raw)
	except (TypeError, ValueError):
		frappe.throw(_("Invalid {0} submitted.").format(label), frappe.ValidationError)


def _build_proctoring_record(
	quiz_details: dict,
	violation_count: int,
	submission_reason: str,
	violation_events: str | None,
) -> dict:
	"""Decide what proctoring evidence is actually stored for a submission.

	Every field here is reported by the learner's own browser, so the fields are checked against
	each other rather than believed one at a time. The event log is treated as the record and the
	stored count is derived from it, so a learner cannot log five tab switches and report zero,
	nor inflate a count past the events behind it. A caller that sends no event list at all (the
	pagehide beacon) keeps its reported count — there is nothing to derive from — but still cannot
	claim a reason its count does not support.

	What cross-checking cannot do is catch a client that reports nothing. An empty event list with
	a zero count is indistinguishable from an attempt that had nothing to report, and no rule here
	can separate them while the browser is the only witness — tightening one field only moves
	which field a tampered client has to lie about. So a clean log is the absence of evidence, not
	evidence of absence. Making silence itself suspicious takes a client that checks in on a
	schedule, so that a gap in the trail is the finding.
	"""
	reason = submission_reason if submission_reason in SUBMISSION_REASONS else "manual"

	if not quiz_details.enable_proctoring:
		# Nothing was being watched, so there is no evidence to keep whatever the client sent.
		return {
			"violation_count": 0,
			"submission_reason": "manual" if reason == "max_violations" else reason,
			"events": [],
		}

	events = _normalise_violation_events(violation_events)
	if violation_events:
		count = sum(1 for event in events if event["severity"] == "violation")
	else:
		count = cint(violation_count)

	max_violations = cint(quiz_details.max_violations)
	# The count is the evidence; make the reason agree with it in both directions.
	if max_violations and count >= max_violations:
		reason = "max_violations"
	elif reason == "max_violations":
		reason = "manual"

	return {"violation_count": count, "submission_reason": reason, "events": events}


def _normalise_violation_events(raw_events: str | None) -> list[dict]:
	"""Coerce the client's event list into rows we are willing to store: a known event type, a
	known severity, and a timestamp that cannot be in the future."""
	if not raw_events:
		return []

	events = _parse_json_arg(raw_events, _("violation events"))
	if not isinstance(events, list):
		frappe.throw(_("Invalid violation events submitted."), frappe.ValidationError)

	received_at = now_datetime()
	normalised = []
	for event in events[:MAX_VIOLATION_EVENTS]:
		if not isinstance(event, dict):
			continue
		event_type = event.get("eventType") or event.get("event_type")
		if event_type not in VIOLATION_EVENT_TYPES:
			continue
		severity = event.get("severity")
		normalised.append(
			{
				"event_type": event_type,
				"severity": severity if severity in ("violation", "warning") else "violation",
				"timestamp": _violation_event_timestamp(event.get("timestamp"), received_at),
				"frame": _violation_event_frame(event.get("frame")),
			}
		)
	return normalised


def _violation_event_frame(raw_frame: object) -> str | None:
	"""Keep the camera still only if it is plausibly one. Anything else is dropped rather than
	thrown for: the frame is supporting evidence, and losing it must not cost the submission."""
	if not isinstance(raw_frame, str):
		return None
	if not raw_frame.startswith("data:image/"):
		return None
	if len(raw_frame) > MAX_VIOLATION_FRAME_CHARS:
		return None
	return raw_frame


def _violation_event_timestamp(raw_timestamp: str, received_at: datetime.datetime) -> datetime.datetime:
	"""JS sends Date.toISOString(), which is always UTC — store it in the site's timezone so the
	instructor's activity table reads in the same clock as every other date on the page. A stamp
	we cannot parse, or one from a client clock running ahead of ours, becomes the receive time."""
	if not raw_timestamp:
		return received_at
	try:
		timestamp = convert_utc_to_system_timezone(get_datetime(raw_timestamp)).replace(tzinfo=None)
	except Exception:
		return received_at
	return received_at if not timestamp or timestamp > received_at else timestamp
