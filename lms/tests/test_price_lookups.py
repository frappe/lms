from unittest.mock import MagicMock, patch

import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_course_card_details


class TestPriceLookups(BaseTestUtils):
	def setUp(self):
		super().setUp()
		# Only this request's own lookups count.
		self._forget_lookups()
		self.addCleanup(self._forget_lookups)
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(frappe.clear_document_cache, "LMS Settings", "LMS Settings")

	def _forget_lookups(self):
		if hasattr(frappe.local, "request_cache"):
			frappe.local.request_cache.clear()

	def _price_rows(self, show_usd):
		frappe.db.set_single_value("LMS Settings", "show_usd_equivalent", show_usd)
		frappe.db.delete("Payment Country", {"parent": "LMS Settings"})
		frappe.clear_document_cache("LMS Settings", "LMS Settings")
		rows = [
			frappe._dict(name=f"row-{i}", paid_course=1, published=1, course_price=1000, currency="INR")
			for i in range(3)
		]

		def answer(url, **kwargs):
			if "ip-api" in url:
				return MagicMock(json=lambda: {"status": "success", "countryCode": "in"})
			return MagicMock(json=lambda: {"rates": {"USD": 0.01}})

		with patch("lms.lms.utils.requests.get", side_effect=answer) as get:
			return get_course_card_details(rows), get

	def test_a_list_looks_up_the_country_and_the_rate_once(self):
		rows, get = self._price_rows(show_usd=1)
		self.assertEqual([(row.amount, row.currency) for row in rows], [(10, "USD")] * 3)
		self.assertEqual(get.call_count, 2)
		for call in get.call_args_list:
			self.assertIn("timeout", call.kwargs)

	def test_a_site_that_converts_nothing_looks_up_nothing(self):
		rows, get = self._price_rows(show_usd=0)
		self.assertEqual([(row.amount, row.currency) for row in rows], [(1000, "INR")] * 3)
		get.assert_not_called()
