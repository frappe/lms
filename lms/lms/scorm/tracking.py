"""SCORM progress: the CMI values a package sets are stored, and the server decides from
them, and the manifest's mastery score, whether the lesson is complete."""

import json
import re
from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from lms.lms.lessons.completion import can_complete_lesson, is_scorm_lesson

SUSPEND_DATA = "cmi.suspend_data"
MAX_SUSPEND_DATA = 64 * 1024
MAX_VALUE = 1024
# Bounds on the cmi.* values the LMS does not track, which go to the lms_scorm_data_handlers hooks.
SITE_DATA_HOOK = "lms_scorm_data_handlers"
MAX_SITE_KEYS = 100
MAX_KEY_LENGTH = 255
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
SESSIONS = "lms.sessions"
TIME_STATE = (SESSION, SESSION_SECONDS, PAST_SECONDS, SESSIONS)
# One player visit counts for at most a day, and only the latest visits are kept apart.
MAX_SESSION_SECONDS = 86400
MAX_SESSIONS = 20
MAX_DURATION_LENGTH = 40
SCORM_12_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)")
ISO_DURATION = re.compile(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(\d+(?:\.\d+)?S)?)?")


def save_progress(
	enrollment: Document, lesson: str, values: dict, recorded: bool = False, session: str | None = None
) -> float:
	"""Store what the package reported for `enrollment`'s member and complete the lesson when
	the stored state says so. `session` names the player's visit, which the time spent is
	counted per. Returns the course progress."""
	if not is_scorm_lesson(lesson):
		frappe.throw(_("This lesson is not a SCORM package."))
	enrollment.check_lesson_open(lesson)
	row = get_row(enrollment.member, lesson, recorded)
	values = parse_values(values)
	reported = clean_values(values)
	state = {**load_state(row and row.scorm_state), **reported}
	time_spent = track_time(state, reported, session)
	was_complete = bool(row and row.status == "Complete")
	if row and was_complete:
		# A completed lesson keeps its state; only the time spent reviewing it still counts.
		state = {**load_state(row.scorm_state), **{key: state[key] for key in TIME_STATE if key in state}}

	suspend_data = state.pop(SUSPEND_DATA, None)
	completed = (
		not was_complete
		and is_complete(state, get_mastery_score(lesson))
		and can_complete_lesson(lesson, enrollment.member)
	)
	fields = {
		"status": "Complete" if completed or was_complete else "Partially Complete",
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
		progress.flags.recount_by_caller = True
		# nosemgrep: lms-unjustified-ignore-permissions - the member's own progress, after the lock, gate and requirement checks
		progress.update(fields).save(ignore_permissions=True)
	else:
		# Not a save: packages report about once a second, and the doctype tracks changes, so a
		# save would write a Version of the whole state (up to 64 KB of suspend data) each time.
		frappe.db.set_value("LMS Course Progress", row.name, fields)
	run_site_data_hooks(enrollment, lesson, values)
	return enrollment.update_progress(lesson, completed)


def run_site_data_hooks(enrollment: Document, lesson: str, values: dict) -> None:
	"""Hand the report's untracked cmi.* values to each `lms_scorm_data_handlers` hook, after
	the progress write and the caller's enrollment and lesson checks. A hook that raises fails
	the report."""
	site_values = get_site_values(values)
	if not site_values:
		return
	for handler in frappe.get_hooks(SITE_DATA_HOOK):
		frappe.get_attr(handler)(
			enrollment=enrollment, lesson=lesson, member=enrollment.member, values=dict(site_values)
		)


def get_site_values(values: dict) -> dict[str, str]:
	"""The cmi.* values the LMS does not track, as bounded strings, at most MAX_SITE_KEYS."""
	site_values = {
		key: str(value)[:MAX_VALUE]
		for key, value in values.items()
		if isinstance(key, str)
		and key.startswith("cmi.")
		and len(key) <= MAX_KEY_LENGTH
		and key not in TRACKED_KEYS
		and key not in SESSION_TIMES
		and key != SUSPEND_DATA
	}
	if len(site_values) > MAX_SITE_KEYS:
		frappe.logger("lms.scorm").warning(
			"SCORM report kept %s of %s site keys", MAX_SITE_KEYS, len(site_values)
		)
		site_values = dict(list(site_values.items())[:MAX_SITE_KEYS])
	return site_values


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


def track_time(state: dict[str, Any], reported: dict[str, str], session: str | None) -> float:
	"""Count the session time the package `reported` into `state` and return the seconds spent
	in all sessions. Each session keeps its own time, so two open tabs don't count twice."""
	sessions = get_sessions(state)
	if SESSION in state:  # rows saved before sessions were kept apart hold one open session
		sessions.setdefault(str(state.pop(SESSION)), flt(state.get(SESSION_SECONDS)))
	state.pop(SESSION_SECONDS, None)
	for key in SESSION_TIMES:
		seconds = parse_duration(reported.pop(key, None))
		state.pop(key, None)
		if seconds is not None:
			sessions[str(session or "")[:MAX_VALUE]] = min(seconds, MAX_SESSION_SECONDS)
	past = flt(state.get(PAST_SECONDS))
	while len(sessions) > MAX_SESSIONS:
		past += flt(sessions.pop(next(iter(sessions))))
	state[PAST_SECONDS], state[SESSIONS] = past, sessions
	return get_time_spent(state)


def get_sessions(state: dict[str, Any]) -> dict[str, float]:
	sessions = state.get(SESSIONS)
	return sessions if isinstance(sessions, dict) else {}


def get_time_spent(state: dict[str, Any]) -> float:
	open_seconds = flt(state.get(SESSION_SECONDS))
	return (
		flt(state.get(PAST_SECONDS))
		+ open_seconds
		+ sum(flt(value) for value in get_sessions(state).values())
	)


def parse_duration(value: str | None) -> float | None:
	"""Seconds in a SCORM 1.2 time (HHHH:MM:SS.SS) or a SCORM 2004 ISO 8601 duration."""
	if not value or len(value) > MAX_DURATION_LENGTH:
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


def parse_values(values: dict | str | None) -> dict:
	if isinstance(values, str):
		values = json.loads(values or "{}")
	if not isinstance(values, dict):
		frappe.throw(_("values must be an object"))
	return values


def clean_values(values: dict) -> dict:
	"""Only the tracked keys, as bounded strings."""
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
	spent = get_time_spent(state)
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
