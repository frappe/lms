# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe

from lms.lms.ai import conversation, openings
from lms.lms.test_helpers import BaseTestUtils


class TestSessionSync(BaseTestUtils):
	"""The flow server writes a conversation's session as replies land; reading it must not race."""

	def test_an_opening_still_being_written_is_not_synced(self):
		with (
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(conversation, "transcript") as transcript,
		):
			self.assertIsNone(conversation.opening("some-session"))
		transcript.assert_not_called()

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
