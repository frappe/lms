"""A conversation's opening, written while the learner reads the screen before it.

Opening a session and having the model write its first reply takes seconds. A lesson and a
role-play each show a screen with a Start button first, so the page asks for the conversation
when that screen shows, and Start takes the session whose opening is already written."""

import json
from collections.abc import Callable

import frappe
from frappe.utils import add_to_date, now_datetime

# A screen left open longer than this gets a fresh opening, so the brief stays current.
WAITING_FOR = 30 * 60


# How long a second ask waits for the first to open the session, and how long one may hold it.
OPENING_LOCK_SECONDS = 20


def prepared(assignment: str, index: int, open_session: Callable) -> str:
	"""The session waiting for this learner's step, opened with `open_session` when none is.
	The page can ask twice at once, say when Student view mounts the step again: one opens it,
	the other waits and takes the same session, so a learner never has two."""
	key = _key(assignment, index)
	with frappe.cache.lock(
		frappe.cache.make_key(f"{key}:lock"),
		timeout=OPENING_LOCK_SECONDS,
		blocking_timeout=OPENING_LOCK_SECONDS,
	):
		name = frappe.cache.get_value(key)
		if not _waiting(name):
			name = open_session().name
			# Committed before the lock goes, or the second ask would not see the session.
			frappe.db.commit()  # nosemgrep: frappe-manual-commit - the waiting ask reads it next
			frappe.cache.set_value(key, name, expires_in_sec=WAITING_FOR)
	return name


def waiting(assignment: str, index: int) -> str | None:
	"""The session waiting for this step, if there is one; never opens one."""
	name = frappe.cache.get_value(_key(assignment, index))
	return name if _waiting(name) else None


def take(assignment: str, index: int, agent: str, title: str, situations: list[str]) -> str | None:
	"""The waiting session, once: a second Start opens a new conversation. `situations` are those
	the brief would carry now, so a session opened before a reset is never taken."""
	key = _key(assignment, index)
	name = frappe.cache.get_value(key)
	frappe.cache.delete_value(key)
	if _waiting(name):
		return name
	if name := _unused_session(agent, title, situations):
		frappe.logger("lms").info(f"opening for {assignment} missed the cache; reused {name}")
	return name


def _unused_session(agent: str, title: str, situations: list[str]) -> str | None:
	"""A session opened for this step that the cache lost: the learner's newest one for it that
	holds only its brief, that no lesson has taken, and whose brief recalls what they told Lumi
	now and nothing they told her before a reset."""
	since = add_to_date(now_datetime(), seconds=-WAITING_FOR)
	for name in frappe.get_all(
		"Flow Session",
		filters={"owner": frappe.session.user, "agent": agent, "title": title, "creation": (">", since)},
		pluck="name",
		order_by="creation desc",
		limit=3,
	):
		if frappe.db.exists("LMS Lesson Evidence", {"flow_session": name}):
			continue
		briefs = frappe.get_all(
			"Flow Session Message", filters={"parent": name, "role": "user"}, pluck="content", limit=2
		)
		if len(briefs) == 1 and _brief_situations(briefs[0]) == situations:
			return name
	return None


def _brief_situations(brief: str | None) -> list[str] | None:
	try:
		data = json.loads((brief or "").split("\n", 1)[1])
	except (IndexError, ValueError):
		return None
	if not isinstance(data, dict):
		return None
	return data.get("their_situations", data.get("the_learners_own_situations"))


def forget(assignment: str) -> None:
	"""Drop what waits for a learner whose progress was reset: its brief recalls their old answers."""
	frappe.cache.delete_keys(f"lms:opening:{assignment}:")


def _key(assignment: str, index: int) -> str:
	return f"lms:opening:{assignment}:{index}:{frappe.session.user}"


def _waiting(name: str | None) -> bool:
	return bool(name) and frappe.db.exists("Flow Session", {"name": name, "owner": frappe.session.user})
