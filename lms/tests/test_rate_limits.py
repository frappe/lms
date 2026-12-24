from unittest.mock import MagicMock, patch

import frappe

from lms.lms.rate_limits import rate_limit_per_user
from lms.tests.test_helpers import BaseTestUtils


class TestRateLimitPerUser(BaseTestUtils):
	def test_each_user_has_their_own_count(self):
		@rate_limit_per_user(limit=2, seconds=60)
		def lesson_page_probe():
			return "ok"

		key = frappe.generate_hash(length=8)
		lesson_page_probe.__wrapped__.__name__ = f"probe_{key}"
		with patch.object(frappe.local, "request", MagicMock(), create=True):
			frappe.set_user("Administrator")
			self.assertEqual([lesson_page_probe(), lesson_page_probe()], ["ok", "ok"])
			with self.assertRaises(frappe.TooManyRequestsError):
				lesson_page_probe()
			frappe.set_user("Guest")
			self.set_request_ip("10.0.0.1")
			self.assertEqual(lesson_page_probe(), "ok")
		frappe.set_user("Administrator")
