# Copyright (c) 2026, FOSS United and Contributors
# See license.txt
"""An uploaded archive must not expand without bound.

frappe's upload cap limits only the compressed size; deflate reaches ~1000:1.
"""

import hashlib
import json
import os
import shutil
import struct
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from lms.lms import course_import_export
from lms.lms.course_import_export import import_course_zip
from lms.lms.test_helpers import delete_error_logs_on_cleanup

RATIO_BOMB = b"\0" * (5 * 1024 * 1024)


def incompressible(size):
	"""Deterministic bytes that still defeat DEFLATE: a SHA-256 counter-mode stream."""
	blocks = (hashlib.sha256(i.to_bytes(8, "big")).digest() for i in range(size // 32 + 1))
	return b"".join(blocks)[:size]


def lie_about_size(path, member, declared):
	"""Rewrite the uncompressed size the last member's local and central headers claim."""
	with open(path, "rb") as f:
		data = bytearray(f.read())
	with zipfile.ZipFile(path) as zf:
		info = zf.getinfo(member)
	struct.pack_into("<I", data, info.header_offset + 22, declared)
	central = data.rfind(b"PK\x01\x02")
	struct.pack_into("<I", data, central + 24, declared)
	with open(path, "wb") as f:
		f.write(data)


class TestCourseImportExpansionLimits(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		delete_error_logs_on_cleanup(self)
		self.hash = frappe.generate_hash(length=8).lower()
		self.path = frappe.get_site_path("private", "files", f"expansion-{self.hash}.zip")
		self.addCleanup(lambda: os.path.exists(self.path) and os.remove(self.path))

	def _course_json(self, **extra):
		return json.dumps(
			{
				"title": f"Expansion Course {self.hash}",
				"short_introduction": "x",
				"description": "x",
				"instructors": [{"instructor": "Administrator"}],
				**extra,
			}
		)

	def _write(self, members, compression=zipfile.ZIP_DEFLATED):
		with zipfile.ZipFile(self.path, "w", compression=compression) as zf:
			zf.writestr("course.json", self._course_json())
			for name, content in members:
				zf.writestr(name, content)

	def _import(self):
		return import_course_zip(f"/private/files/{os.path.basename(self.path)}")["course"]

	def _assert_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._import()
		self.assertFalse(frappe.db.exists("LMS Course", {"title": f"Expansion Course {self.hash}"}))

	def test_too_many_members_is_refused(self):
		self._write((f"padding/{i}", b"") for i in range(course_import_export.MAX_ARCHIVE_MEMBERS))
		self._assert_refused()

	def test_a_member_compressed_past_the_ratio_is_refused(self):
		self._write([("padding.bin", RATIO_BOMB)])
		self._assert_refused()

	def test_expanding_past_the_total_is_refused(self):
		self._write(
			[("a.bin", incompressible(40_000)), ("b.bin", incompressible(40_000))],
			compression=zipfile.ZIP_STORED,
		)
		with patch.object(course_import_export, "MAX_ARCHIVE_BYTES", 64_000):
			self._assert_refused()

	def test_an_oversized_json_member_is_refused_not_skipped(self):
		"""read_json_from_zip swallows read errors into None, which would turn the
		refusal into a silently partial import."""
		padding = incompressible(2_000).hex()
		with zipfile.ZipFile(self.path, "w") as zf:
			zf.writestr("course.json", self._course_json(description=padding))
		with patch.object(course_import_export, "MAX_ARCHIVE_JSON_BYTES", 1_000):
			with self.assertRaises(frappe.ValidationError) as refused:
				self._import()
		self.assertNotIn("Missing course.json", str(refused.exception))

	def test_small_well_compressed_members_still_import(self):
		self._write([("padding.bin", b"\0" * course_import_export.MIN_RATIO_CHECK_BYTES)])
		course = self._import()
		self.assertTrue(frappe.db.exists("LMS Course", course))
