import frappe

from lms.lms.api import get_payment_gateway_details
from lms.lms.test_helpers import BaseTestUtils


class TestPaymentGatewayDetails(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=6)
		# Google Settings stands in for a provider's settings: only System Managers read both.
		self.gateway = frappe.get_doc(
			{
				"doctype": "Payment Gateway",
				"gateway": f"Gateway {self.hash}",
				"gateway_settings": "Google Settings",
				"gateway_controller": "Google Settings",
			}
		).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _details_as(self, *roles):
		user = self._create_user(f"gateway-{self.hash}@example.com", "Gateway", "Reader", list(roles))
		frappe.set_user(user.name)
		return get_payment_gateway_details(self.gateway.name)

	def test_a_moderator_without_access_to_the_settings_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self._details_as("Moderator")

	def test_a_system_manager_gets_the_settings(self):
		frappe.db.set_single_value("Google Settings", "client_id", self.hash)
		details = self._details_as("Moderator", "System Manager")

		self.assertEqual(details["data"].client_id, self.hash)
		self.assertEqual(details["doctype"], "Google Settings")
		self.assertIn("client_id", [field["name"] for field in details["fields"]])

	def test_a_gateway_without_settings_is_reported(self):
		self.gateway.db_set({"gateway_settings": None, "gateway_controller": None})
		with self.assertRaisesRegex(frappe.ValidationError, "Settings not found"):
			get_payment_gateway_details(self.gateway.name)
