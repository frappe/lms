"""SCORM progress: the CMI values a package sets are stored, and the server decides from
them, and the manifest's mastery score, whether the lesson is complete."""

import json
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

SUSPEND_DATA = "cmi.suspend_data"
MAX_SUSPEND_DATA = 64 * 1024
MAX_VALUE = 1024
# The values completion and resuming need, SCORM 1.2 and 2004. Everything else is dropped.
TRACKED_KEYS = {
	"cmi.core.lesson_status",
	"cmi.core.lesson_location",
	"cmi.core.score.raw",
	"cmi.core.score.min",
	"cmi.core.score.max",
	"cmi.completion_status",
	"cmi.success_status",
	"cmi.location",
	"cmi.score.raw",
	"cmi.score.min",
	"cmi.score.max",
	"cmi.score.scaled",
}
DONE = {"passed", "completed"}
# What the package reports for this session -> what it reads back as the time of all before it.
SESSION_TIMES = {"cmi.core.session_time": "cmi.core.total_time", "cmi.session_time": "cmi.total_time"}
# Kept in the state beside the CMI values; the package never reads them.
SESSION = "lms.session"
SESSION_SECONDS = "lms.session_seconds"
PAST_SECONDS = "lms.past_seconds"
TIME_STATE = (SESSION, SESSION_SECONDS, PAST_SECONDS)
SCORM_12_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)")
ISO_DURATION = re.compile(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(\d+(?:\.\d+)?S)?)?")


def save_progress(
	enrollment: Document, lesson: str, values: dict, recorded: bool = False, session: str | None = None
) -> float:
	"""Store what the package reported for `enrollment`'s member and complete the lesson when
	the stored state says so. `session` names the player's visit, which the time spent is
	counted per. Returns the course progress."""
	from lms.lms.lessons.completion import can_complete_lesson, is_scorm_lesson

	if not is_scorm_lesson(lesson):
		frappe.throw(_("This lesson is not a SCORM package."))
	enrollment.check_lesson_open(lesson)
	row = get_row(enrollment.member, lesson, recorded)
	reported = clean_values(values)
	state = {**load_state(row and row.scorm_state), **reported}
	time_spent = track_time(state, reported, session)
	if row and row.status == "Complete":
		# A completed lesson keeps its state; only the time spent reviewing it still counts.
		kept = {**load_state(row.scorm_state), **{key: state[key] for key in TIME_STATE if key in state}}
		frappe.db.set_value(
			"LMS Course Progress", row.name, {"scorm_state": json.dumps(kept), "time_spent": time_spent}
		)
		return enrollment.update_progress(lesson, completed=False)

	suspend_data = state.pop(SUSPEND_DATA, None)
	completed = is_complete(state, get_mastery_score(lesson)) and can_complete_lesson(
		lesson, enrollment.member
	)
	fields = {
		"status": "Complete" if completed else "Partially Complete",
		"scorm_state": json.dumps(state),
		"time_spent": time_spent,
	}
	if completed:
		fields["scorm_content"] = ""
	elif suspend_data is not None:
		fields["scorm_content"] = suspend_data
	if not row:
		if not enrollment.add_progress(lesson, **fields):
			return save_progress(enrollment, lesson, values, recorded=True, session=session)
	elif completed:
		# A save, so its events fire; the reports before it are only state.
		progress = frappe.get_doc("LMS Course Progress", row.name, for_update=True)
		# nosemgrep: lms-unjustified-ignore-permissions - the member's own progress, after the lock, gate and requirement checks
		progress.update(fields).save(ignore_permissions=True)
	else:
		frappe.db.set_value("LMS Course Progress", row.name, fields)
	return enrollment.update_progress(lesson, completed)


def get_row(member: str, lesson: str, recorded: bool) -> frappe._dict | None:
	"""The lesson's progress row as it is now, locked. This request's snapshot, which can miss
	what a parallel report committed, only tells whether there is one, unless it is `recorded`:
	a locking read that finds none would hold up other learners' inserts."""
	filters = {"lesson": lesson, "member": member}
	if not recorded:
		filters = frappe.db.get_value("LMS Course Progress", filters)
	return filters and frappe.db.get_value(
		"LMS Course Progress", filters, ["name", "status", "scorm_state"], as_dict=True, for_update=True
	)


def track_time(state: dict, reported: dict, session: str | None) -> float:
	"""Count the session time the package `reported` into `state` and return the seconds
	spent in all sessions. A new `session` closes the last one, whose time joins the past."""
	past, current = flt(state.get(PAST_SECONDS)), flt(state.get(SESSION_SECONDS))
	if session and session != state.get(SESSION):
		past, current = past + current, 0.0
		state[SESSION] = str(session)[:MAX_VALUE]
	for key in SESSION_TIMES:
		seconds = parse_duration(reported.pop(key, None))
		state.pop(key, None)
		if seconds is not None:
			current = seconds
	state[PAST_SECONDS], state[SESSION_SECONDS] = past, current
	return past + current


def parse_duration(value: str | None) -> float | None:
	"""Seconds in a SCORM 1.2 time (HHHH:MM:SS.SS) or a SCORM 2004 ISO 8601 duration."""
	if not value:
		return None
	if match := SCORM_12_TIME.fullmatch(value):
		hours, minutes, seconds = match.groups()
		return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
	match = ISO_DURATION.fullmatch(value)
	if not match or value in ("P", "PT") or value.endswith("T"):
		return None
	years, months, days, hours, minutes, seconds = match.groups()
	whole = [int(part or 0) for part in (years, months, days, hours, minutes)]
	units = (365 * 86400, 30 * 86400, 86400, 3600, 60)
	return sum(part * unit for part, unit in zip(whole, units, strict=True)) + flt((seconds or "0S")[:-1])


def format_scorm_12_time(seconds: float) -> str:
	hours, rest = divmod(min(seconds, 9999 * 3600 + 3599.99), 3600)
	minutes, rest = divmod(rest, 60)
	return f"{int(hours):04d}:{int(minutes):02d}:{rest:05.2f}"


def clean_values(values: dict | str | None) -> dict:
	"""Only the tracked keys, as bounded strings."""
	if isinstance(values, str):
		values = json.loads(values or "{}")
	if not isinstance(values, dict):
		frappe.throw(_("values must be an object"))
	cleaned = {
		key: str(value)[:MAX_VALUE]
		for key, value in values.items()
		if key in TRACKED_KEYS or key in SESSION_TIMES
	}
	if SUSPEND_DATA in values:
		cleaned[SUSPEND_DATA] = str(values[SUSPEND_DATA])[:MAX_SUSPEND_DATA]
	return cleaned


def load_state(raw: str | dict | None) -> dict:
	state = json.loads(raw) if isinstance(raw, str) and raw else raw
	return state if isinstance(state, dict) else {}


def is_complete(state: dict, mastery_score: float | None) -> bool:
	"""Passed or completed, never failed, and at or above the mastery score when there is one."""
	lesson_status = state.get("cmi.core.lesson_status")
	success_status = state.get("cmi.success_status")
	if "failed" in (lesson_status, success_status):
		return False
	done = (
		lesson_status in DONE
		or state.get("cmi.completion_status") == "completed"
		or success_status == "passed"
	)
	if not done or not mastery_score:
		return done
	score = get_score(state)
	# Rounded: 0.58 * 100 is 57.99999999999999.
	return score is not None and flt(score, 6) >= flt(mastery_score, 6)


def get_score(state: dict) -> float | None:
	"""Out of 100: 2004's scaled score, else the raw score."""
	if state.get("cmi.score.scaled") not in (None, ""):
		return flt(state["cmi.score.scaled"]) * 100
	raw = state.get("cmi.score.raw") or state.get("cmi.core.score.raw")
	return flt(raw) if raw not in (None, "") else None


def get_mastery_score(lesson: str) -> float | None:
	chapter = frappe.db.get_value("Course Lesson", lesson, "chapter")
	package = chapter and frappe.db.get_value("Course Chapter", chapter, "scorm")
	return package and frappe.db.get_value("LMS SCORM Package", package, "mastery_score")


def get_initial_values(user: str, lesson: str | None, data_from_lms: str | None = None) -> dict:
	"""What the package reads back when it starts: the learner's saved place and status."""
	progress = None
	if lesson:
		progress = frappe.db.get_value(
			"LMS Course Progress",
			{"member": user, "lesson": lesson},
			["status", "scorm_content", "scorm_state"],
			as_dict=True,
		)
	state = load_state(progress and progress.scorm_state)
	spent = flt(state.get(PAST_SECONDS)) + flt(state.get(SESSION_SECONDS))
	state = {key: value for key, value in state.items() if key not in TIME_STATE}
	saved = (progress and progress.scorm_content) or ""
	complete = bool(progress and progress.status == "Complete")
	return {
		**state,
		"cmi.core.lesson_status": "passed" if complete else state.get("cmi.core.lesson_status", "incomplete"),
		"cmi.completion_status": "completed" if complete else state.get("cmi.completion_status", "unknown"),
		"cmi.core.entry": "resume" if saved else "ab-initio",
		"cmi.entry": "resume" if saved else "ab-initio",
		"cmi.launch_data": data_from_lms or "",
		"cmi.core.total_time": format_scorm_12_time(spent),
		"cmi.total_time": f"PT{round(spent, 2)}S",
		SUSPEND_DATA: saved,
	}
