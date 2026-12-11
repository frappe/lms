"""A conversation's opening, written while the learner reads the screen before it.

Opening a session and having the model write its first reply takes seconds. A lesson and a
role-play each show a screen with a Start button first, so the page asks for the conversation
when that screen shows, and Start takes the session whose opening is already written."""

from collections.abc import Callable
from contextlib import suppress

import frappe
from frappe.utils import add_to_date, now_datetime
from redis.exceptions import LockError
from redis.lock import Lock

# A screen left open longer than this gets a fresh opening, so the brief stays current.
WAITING_FOR = 30 * 60


# How long a second ask waits for the first to open the session, and how long one may hold it.
OPENING_LOCK_SECONDS = 20


def prepared(assignment: str, index: int, open_session: Callable) -> str:
	"""The session waiting for this learner's step, opened with `open_session` when none is.
	The page can ask twice at once, say when Student view mounts the step again: one opens it,
	the other waits and takes the same session, so a learner never has two."""
	key = _key(assignment, index)
	with _opening(key):
		_read_afresh()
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


def take(assignment: str, index: int, agent: str, title: str, brief: Callable[[], str]) -> str | None:
	"""The waiting session, once: a second Start opens a new conversation. `brief` gives the one
	this step would send now, so a session opened for another course, or before a reset, is not
	taken. It is built only when the cache missed: a brief searches the course material.
	Call it before the request writes anything: a sync's retry rolls the transaction back."""
	key = _key(assignment, index)
	# A Start that lands while the session is still being opened waits for it, and takes it.
	# One still opening after the wait is left behind: Start goes on and opens its own.
	lock = _opening(key)
	held = lock.acquire()
	try:
		_read_afresh()
		name = frappe.cache.get_value(key)
		frappe.cache.delete_value(key)
	finally:
		if held:
			with suppress(LockError):  # it ran out while this held it; nothing left to free
				lock.release()
	if _waiting(name):
		return name
	if name := _unused_session(agent, title, brief()):
		frappe.logger("lms").info(f"opening for {assignment} missed the cache; reused {name}")
	return name


def _opening(key: str) -> Lock:
	"""Held while a step's session is opened, and while Start takes it."""
	return frappe.cache.lock(
		frappe.cache.make_key(f"{key}:lock"),
		timeout=OPENING_LOCK_SECONDS,
		blocking_timeout=OPENING_LOCK_SECONDS,
	)


def _unused_session(agent: str, title: str, brief: str) -> str | None:
	"""A session opened for this step that the cache lost: the learner's newest one with this
	brief and nothing else in it, that no lesson has taken."""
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
		_sync(name)
		briefs = frappe.get_all(
			"Flow Session Message", filters={"parent": name, "role": "user"}, pluck="content", limit=2
		)
		if briefs == [brief]:
			return name
	return None


def _sync(session: str) -> None:
	"""Its messages reach this site only on a sync, which may not have happened yet."""
	from lms.lms.ai import conversation, owner

	with owner.as_system():
		conversation.sync_session(session)


def forget(assignment: str) -> None:
	"""Drop what waits for a learner whose progress was reset: its brief recalls their old answers."""
	frappe.cache.delete_keys(f"lms:opening:{assignment}:")


def _key(assignment: str, index: int) -> str:
	return f"lms:opening:{assignment}:{index}:{frappe.session.user}"


def _waiting(name: str | None) -> bool:
	return bool(name) and frappe.db.exists("Flow Session", {"name": name, "owner": frappe.session.user})


def _read_afresh() -> None:
	"""An ask that waited for the lock reads the database as it was when its request began, before
	the first ask saved the session: it found none and opened a second, which took as long again.
	Ending the transaction makes its next read current. The ask has written nothing yet, and a
	locking read is no way round it: MariaDB refuses one on a row changed since the first read."""
	if frappe.flags.in_test:
		return  # a test's transaction is the test's to end
	frappe.db.commit()  # nosemgrep: frappe-manual-commit - read-only so far, see above
