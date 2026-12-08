# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from types import SimpleNamespace
from unittest.mock import patch

import frappe

from lms.lms.ai import material
from lms.lms.test_helpers import BaseTestUtils


class TestSharedReading(BaseTestUtils):
	"""A long PDF's pages are shared with helper jobs, so reading it takes a fraction of the time."""

	def setUp(self):
		super().setUp()
		self.goal, self.document = "reading-test-course", "QMS.pdf"
		self.pages = [
			(material.PAGE_TITLE.format(file=self.document, page=n), f"Page {n}") for n in range(1, 13)
		]
		self.reader = material.Reader.__new__(material.Reader)
		self.reader.goal, self.reader.document = self.goal, self.document
		self.reader.kb = SimpleNamespace(name="Course reading-test-course")
		self.saved: list[str] = []
		self.addCleanup(material.clear_reading, self.goal, [self.document])
		# A test cannot commit; the snapshot it ends is checked on its own below.
		self.refresh = patch.object(material, "_see_helpers_saves").start()
		self.addCleanup(patch.stopall)

	def _save(self, kb, title, text=None, file_url=None):
		self.saved.append(title)
		return True

	def _read(self, enqueue):
		with (
			patch.object(material, "index_part", side_effect=self._save),
			patch.object(material, "_pages_read", return_value=0),
			patch.object(frappe, "get_all", side_effect=lambda *args, **kwargs: list(self.saved)),
			patch.object(frappe, "enqueue", side_effect=enqueue) as enqueued,
		):
			self.reader.read_shared(self.pages, len(self.pages))
		return enqueued

	# Guards a long PDF never finishing when no worker is free for the helpers.
	def test_every_page_is_saved_once_with_no_helper_running(self):
		enqueued = self._read(enqueue=lambda *args, **kwargs: None)

		helpers = min(material.READING_HELPERS, len(self.pages) // material.PAGES_PER_HELPER)
		self.assertEqual(enqueued.call_count, helpers)
		self.assertEqual(self.saved, [title for title, _ in self.pages])

	def test_a_helper_takes_pages_and_none_is_saved_twice(self):
		def run_helper(method, **kwargs):
			# One helper empties the list before the reading job gets to it.
			if not self.saved:
				material.read_pages_from(kwargs["goal"], kwargs["document"], self.reader.kb, kwargs["total"])

		self._read(enqueue=run_helper)

		self.assertEqual(sorted(self.saved), sorted(title for title, _ in self.pages))

	# Guards a page lost when a helper job dies after taking it off the list.
	def test_a_page_a_dead_helper_took_is_read_again(self):
		def helper_dies(method, **kwargs):
			if not self.saved and not getattr(self, "died", False):
				self.died = True
				frappe.cache.lpop(material._page_queue(self.goal, self.document))

		with (
			patch.object(material, "index_part", side_effect=self._save),
			patch.object(material, "_pages_read", return_value=0),
			patch.object(material, "_wait_for_pages_in_hand"),
			patch.object(frappe, "get_all", side_effect=lambda *args, **kwargs: list(self.saved)),
			patch.object(frappe, "enqueue", side_effect=helper_dies),
		):
			self.reader.read_shared(self.pages, len(self.pages))

		self.assertEqual(sorted(self.saved), sorted(title for title, _ in self.pages))

	def test_a_page_the_provider_keeps_refusing_stops_every_reader(self):
		def refuse_the_third(kb, title, text=None, file_url=None):
			self.saved.append(title)
			return len(self.saved) != 3

		with (
			patch.object(material, "index_part", side_effect=refuse_the_third),
			patch.object(material, "_pages_read", return_value=0),
			patch.object(frappe, "get_all", side_effect=lambda *args, **kwargs: []),
			patch.object(frappe, "enqueue"),
		):
			self.reader.read_shared(self.pages, len(self.pages))

		self.assertEqual(len(self.saved), 3)
		self.assertFalse(frappe.cache.llen(material._page_queue(self.goal, self.document)))

	# Guards pages saved twice: the job's old read snapshot hid pages helpers had saved.
	def test_the_check_for_left_pages_sees_what_helpers_saved(self):
		calls = []
		self.refresh.side_effect = lambda: calls.append("refresh")
		with (
			patch.object(frappe, "get_all", side_effect=lambda *a, **k: calls.append("read") or []),
			patch.object(material, "index_part", return_value=True),
		):
			self.reader.read_missing(self.pages[:1], 1)
		self.assertEqual(calls[:2], ["refresh", "read"])

	def test_a_short_file_reads_alone(self):
		short = self.pages[: material.PAGES_PER_HELPER - 1]
		with (
			patch.object(self.reader, "parts", return_value=short),
			patch.object(material, "index_part", side_effect=self._save),
			patch.object(frappe, "get_all", return_value=[]),
			patch.object(frappe, "enqueue") as enqueued,
		):
			self.reader.read()

		enqueued.assert_not_called()
		self.assertEqual(self.saved, [title for title, _ in short])
