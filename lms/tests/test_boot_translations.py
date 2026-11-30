from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from lms.www import _lms


class TestBootTranslations(UnitTestCase):
	"""The page's translations come from an endpoint and version that exist on this Frappe.
	The backport of #3296 imported Frappe develop's helpers, which Frappe 16 lacks, so every
	Learning page failed to load there."""

	def test_the_translations_endpoint_exists(self):
		method = _lms.translations_url().removeprefix("/api/method/")
		self.assertTrue(callable(frappe.get_attr(method)))
		self.assertTrue(_lms.translations_version())

	def test_frappe_without_the_newer_helpers_falls_back(self):
		with patch.object(frappe, "translate", SimpleNamespace()):
			self.assertEqual(_lms.translations_url(), "/api/method/lms.lms.api.get_translations")
			self.assertTrue(_lms.translations_version())
