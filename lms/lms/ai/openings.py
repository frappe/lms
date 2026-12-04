"""A conversation's opening, written while the learner reads the screen before it.

Opening a session and having the model write its first reply takes seconds. A lesson and a
role-play each show a screen with a Start button first, so the page asks for the conversation
when that screen shows, and Start takes the session whose opening is already written."""

from collections.abc import Callable

import frappe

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


def take(assignment: str, index: int) -> str | None:
	"""The waiting session, once: a second Start opens a new conversation."""
	key = _key(assignment, index)
	name = frappe.cache.get_value(key)
	frappe.cache.delete_value(key)
	return name if _waiting(name) else None


def forget(assignment: str) -> None:
	"""Drop what waits for a learner whose progress was reset: its brief recalls their old answers."""
	frappe.cache.delete_keys(f"lms:opening:{assignment}:")


def _key(assignment: str, index: int) -> str:
	return f"lms:opening:{assignment}:{index}:{frappe.session.user}"


def _waiting(name: str | None) -> bool:
	return bool(name) and frappe.db.exists("Flow Session", {"name": name, "owner": frappe.session.user})
