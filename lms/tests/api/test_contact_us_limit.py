import frappe
from frappe.utils import set_request

from lms.lms.api import send_contact_us_email
from lms.lms.test_helpers import BaseTestUtils


class TestContactUsLimit(BaseTestUtils):
	def setUp(self):
		super().setUp()
		set_request(method="POST", path="/api/method/lms.lms.api.send_contact_us_email")
		self.addCleanup(delattr, frappe.local, "request")
		self.addCleanup(frappe.set_user, "Administrator")

	def _sender(self):
		return self._create_user(
			f"contact-limit-{frappe.generate_hash(length=8)}@example.com", "Contact", "Limit", ["LMS Student"]
		).name

	def _send_blank(self):
		send_contact_us_email("", "<p>hi</p>")

	def test_each_user_has_an_hourly_limit(self):
		first, second = self._sender(), self._sender()
		frappe.set_user(first)
		for _attempt in range(10):
			with self.assertRaisesRegex(frappe.ValidationError, "add a subject"):
				self._send_blank()
		with self.assertRaises(frappe.RateLimitExceededError):
			self._send_blank()

		frappe.set_user(second)
		with self.assertRaisesRegex(frappe.ValidationError, "add a subject"):
			self._send_blank()
