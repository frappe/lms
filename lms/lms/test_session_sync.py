# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import time
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import add_to_date, now_datetime

from lms.lms.ai import conversation, openings
from lms.lms.test_helpers import BaseTestUtils


class TestSessionSync(BaseTestUtils):
	"""The flow server writes a conversation's session as replies land; reading it must not race."""

	def test_an_opening_still_being_written_is_not_synced(self):
		with (
			patch.object(frappe.db, "get_value", return_value=now_datetime()),
			patch.object(conversation, "sync_session") as sync,
			patch.object(conversation, "transcript") as transcript,
		):
			self.assertIsNone(conversation.opening("some-session"))
		sync.assert_not_called()
		transcript.assert_not_called()

	# Guards a slow Start: a run that ended without telling this site stayed open for minutes.
	def test_an_opening_open_past_a_few_seconds_is_synced_once(self):
		started = add_to_date(now_datetime(), seconds=-conversation.OPENING_STALLED_AFTER - 1)
		frappe.cache.delete_value(frappe.cache.make_key("lms:opening-sync:stalled-session"), make_keys=False)
		with (
			patch.object(frappe.db, "get_value", return_value=started),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(conversation, "sync_session") as sync,
		):
			self.assertIsNone(conversation.opening("stalled-session"))
			self.assertIsNone(conversation.opening("stalled-session"))
		sync.assert_called_once_with("stalled-session")

	# Guards a second session per Start: a poll that lands after Start took the session opened another.
	def test_a_poll_never_opens_a_session(self):
		with patch.object(openings, "_waiting", return_value=False):
			self.assertIsNone(openings.waiting("enrollment-x", "lesson-x"))

	def test_start_takes_a_session_the_cache_lost(self):
		with (
			patch.object(frappe.cache, "get_value", return_value=None),
			patch.object(openings, "_unused_session", return_value="left-session") as unused,
		):
			taken = openings.take("enrollment-x", "lesson-x", "agent", "Title", lambda: "BRIEF")
		self.assertEqual(taken, "left-session")
		unused.assert_called_once_with("agent", "Title", "BRIEF")

	# Guards a slow Start: a brief searches the course material once per key idea.
	def test_start_builds_no_brief_when_the_session_waits(self):
		brief = MagicMock()
		with (
			patch.object(frappe.cache, "get_value", return_value="waiting-session"),
			patch.object(frappe.cache, "delete_value"),
			patch.object(openings, "_waiting", return_value=True),
		):
			taken = openings.take("enrollment-x", "lesson-x", "agent", "Title", brief)
		self.assertEqual(taken, "waiting-session")
		brief.assert_not_called()

	# Guards Start taking a session that carries another lesson's brief, or one from before a reset.
	def test_only_a_session_with_this_brief_is_taken(self):
		with (
			patch.object(
				frappe, "get_all", side_effect=[["other", "this"], ["BRIEF\nother"], ["BRIEF\nthis"]]
			),
			patch.object(frappe.db, "exists", return_value=False),
			patch.object(openings, "_sync") as sync,
		):
			self.assertEqual(openings._unused_session("agent", "Title", "BRIEF\nthis"), "this")
		self.assertEqual(sync.call_count, 2)

	def test_a_sync_that_finds_the_session_changed_tries_again(self):
		session = MagicMock()
		session.sync.side_effect = [frappe.TimestampMismatchError, frappe.QueryDeadlockError, None]
		with (
			patch.object(frappe, "get_doc", return_value=session),
			patch.object(frappe.db, "rollback") as rollback,
			patch.object(conversation.time, "sleep"),
		):
			conversation.sync_session("some-session")
		self.assertEqual(session.sync.call_count, 3)
		self.assertEqual(rollback.call_count, 2)

	def test_a_sync_gives_up_after_its_last_try(self):
		session = MagicMock()
		session.sync.side_effect = frappe.TimestampMismatchError
		with (
			patch.object(frappe, "get_doc", return_value=session),
			patch.object(frappe.db, "rollback"),
			patch.object(conversation.time, "sleep"),
			self.assertRaises(frappe.TimestampMismatchError),
		):
			conversation.sync_session("some-session")
		self.assertEqual(session.sync.call_count, conversation.SYNC_TRIES)

	def test_a_second_ask_takes_the_session_the_first_opened(self):
		opened = MagicMock()
		opened.name = "opened-session"
		open_session = MagicMock(return_value=opened)
		with (
			patch.object(openings, "_waiting", side_effect=[False, True]),
			patch.object(frappe.db, "commit"),
		):
			first = openings.prepared("enrollment-x", "lesson-x", open_session)
			second = openings.prepared("enrollment-x", "lesson-x", open_session)
		frappe.cache.delete_value(openings._key("enrollment-x", "lesson-x"))
		self.assertEqual((first, second), ("opened-session", "opened-session"))
		open_session.assert_called_once()

	# Guards a second session per Start: one pressed while the page's ask still opened the session
	# found nothing waiting and opened another.
	def test_start_waits_for_a_session_still_being_opened(self):
		import threading

		opening, taken = threading.Event(), []
		site, user = frappe.local.site, frappe.session.user
		opened = MagicMock()
		opened.name = "opened-session"

		def open_session():
			opening.set()
			time.sleep(0.5)
			return opened

		def ask():
			frappe.init(site)
			frappe.connect()
			frappe.set_user(user)
			try:
				openings.prepared("enrollment-x", "lesson-slow", open_session)
			finally:
				frappe.destroy()

		# Patched once for both threads: nothing waits until the page's ask has opened the session.
		with patch.object(openings, "_waiting", side_effect=lambda name: name == "opened-session"):
			page = threading.Thread(target=ask)
			page.start()
			opening.wait(5)
			taken.append(openings.take("enrollment-x", "lesson-slow", "agent", "Title", lambda: "BRIEF"))
			page.join()
		self.assertEqual(taken, ["opened-session"])

	# Guards Start failing outright when the page's ask is still opening the session after the wait.
	def test_start_goes_on_when_the_wait_runs_out(self):
		lock = MagicMock()
		lock.acquire.return_value = False
		with (
			patch.object(openings, "_opening", return_value=lock),
			patch.object(frappe.cache, "get_value", return_value=None),
			patch.object(openings, "_unused_session", return_value=None),
		):
			self.assertIsNone(openings.take("enrollment-x", "lesson-x", "agent", "Title", lambda: "BRIEF"))
		lock.release.assert_not_called()

	# Guards a slow lesson start: the key was random, so every lesson searched the material again.
	def test_the_passages_for_a_plan_are_searched_once(self):
		course = frappe._dict(name="course-x", knowledge_base="kb-x", source_files="[]", source_urls="[]")
		key_ideas = [{"idea": 0, "heading": "Deadline", "body": "Three months."}]
		hit = [{"source": "Policy", "content": "Within three months."}]
		with (
			patch.object(conversation.material, "has_material", return_value=True),
			patch("lms.lms.ai.tools._search", return_value=hit) as search,
		):
			first = conversation._idea_passages(course, key_ideas)
			second = conversation._idea_passages(course, key_ideas)
		frappe.cache.delete_value(conversation._passages_key(course, key_ideas))
		self.assertEqual(first, second)
		self.assertEqual(first, {0: ["[Policy] Within three months."]})
		search.assert_called_once()

	# Guards Lumi quoting material that was removed or read again since the passages were kept.
	def test_changed_material_is_searched_again(self):
		course = frappe._dict(name="course-x", knowledge_base="kb-x")
		key_ideas = [{"idea": 0, "heading": "Deadline", "body": "Three months."}]
		indexed = [
			[frappe._dict(parts=4, changed="2026-12-09 10:00:00")],
			[frappe._dict(parts=3, changed="2026-12-09 11:00:00")],
		]
		with patch.object(conversation.frappe, "get_all", side_effect=indexed) as asked:
			before = conversation._passages_key(course, key_ideas)
			after = conversation._passages_key(course, key_ideas)
		self.assertNotEqual(before, after)
		# Only what is read in full counts: a source still being read changes the key when it ends.
		self.assertEqual(asked.call_args.kwargs["filters"]["status"], "Completed")

	# Guards a second session per lesson: an ask that waited while another opened the session read
	# the database as it was before, saw no session, and opened its own.
	def test_a_session_saved_after_this_request_began_is_seen(self):
		import threading

		site, user, name = frappe.local.site, frappe.session.user, "saved-by-the-first-ask"

		def elsewhere(query: str):
			def run():
				frappe.init(site)
				frappe.connect()
				try:
					frappe.db.sql(query, (name, user))
					frappe.db.commit()  # nosemgrep: frappe-manual-commit - another request's save
				finally:
					frappe.destroy()

			thread = threading.Thread(target=run)
			thread.start()
			thread.join()

		frappe.db.count("Flow Session")  # this request's reads begin here
		elsewhere("insert into `tabFlow Session` (name, owner) values (%s, %s)")
		self.addCleanup(elsewhere, "delete from `tabFlow Session` where name = %s and owner = %s")
		self.assertFalse(openings._waiting(name))
		# As in a request: there the read ends the transaction, which a test otherwise keeps.
		frappe.flags.in_test = False
		try:
			openings._read_afresh()
		finally:
			frappe.flags.in_test = True
		frappe.db.savepoint("lms_test")  # what the class rolls back to after the test
		self.assertTrue(openings._waiting(name))
