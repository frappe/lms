# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import set_request

from lms.auth import authenticate
from lms.lms.connector import CLIENT_ID, ensure_gateway_client, return_to_connector

GATEWAY = "https://gateway.example.test"
RETURN_TO = f"{GATEWAY}/connect/return?flow=abc"


class TestConnector(IntegrationTestCase):
	def setUp(self):
		self.enterContext(patch.dict(frappe.conf, {"mcp_gateway_url": GATEWAY}))
		set_request(method="GET", path="/", base_url="https://acme.example.test")

	def tearDown(self):
		frappe.local.response.pop("type", None)
		frappe.local.response.pop("location", None)
		frappe.db.rollback()

	def test_returns_to_the_gateway_with_the_address_the_request_came_in_on(self):
		return_to_connector(RETURN_TO)

		self.assertEqual(frappe.local.response["type"], "redirect")
		self.assertEqual(frappe.local.response["location"], f"{RETURN_TO}&site=acme.example.test")

	def test_refuses_anything_but_the_gateway(self):
		for url in ("https://evil.example.test/connect/return", "http://gateway.example.test/connect/return"):
			with self.assertRaises(frappe.PermissionError):
				return_to_connector(url)

	def test_gateway_client_is_public_and_redirects_only_to_the_gateway(self):
		frappe.delete_doc_if_exists("OAuth Client", CLIENT_ID)
		ensure_gateway_client()

		client = frappe.get_doc("OAuth Client", CLIENT_ID)
		self.assertEqual(client.redirect_uris, f"{GATEWAY}/site/callback")
		self.assertEqual(client.token_endpoint_auth_method, "None")
		self.assertFalse(client.skip_authorization)
		self.assertEqual(client.scopes, "mcp")

	def test_a_learner_signs_in_once_the_site_allows_their_role(self):
		frappe.delete_doc_if_exists("OAuth Client", CLIENT_ID)
		ensure_gateway_client()
		client = frappe.get_doc("OAuth Client", CLIENT_ID)
		learner = frappe.get_doc(
			{
				"doctype": "User",
				"email": "mcp-signin@example.test",
				"first_name": "Learner",
				"roles": [{"role": "LMS Student"}],
			}
		).insert()

		with patch("frappe.mcp.access.additional_roles", return_value=set()):
			self.assertFalse(client.user_has_allowed_role(learner.name))
		with patch("frappe.mcp.access.additional_roles", return_value={"LMS Student"}):
			self.assertTrue(client.user_has_allowed_role(learner.name))

	def test_gateway_client_follows_a_new_gateway_address(self):
		ensure_gateway_client()
		with patch.dict(frappe.conf, {"mcp_gateway_url": "https://other.example.test"}):
			ensure_gateway_client()

		redirect = frappe.db.get_value("OAuth Client", CLIENT_ID, "redirect_uris")
		self.assertEqual(redirect, "https://other.example.test/site/callback")

	def test_gateway_client_is_made_on_install_and_on_migrate(self):
		"""A site that already has Learning gets the client from an update."""
		hook = "lms.lms.connector.ensure_gateway_client"
		self.assertIn(hook, frappe.get_hooks("after_install", app_name="lms"))
		self.assertIn(hook, frappe.get_hooks("after_migrate", app_name="lms"))

	def test_learners_reach_the_mcp_server_when_endpoints_are_blocked(self):
		learner = frappe.get_doc(
			{"doctype": "User", "email": "mcp-learner@example.test", "first_name": "Learner"}
		).insert()
		self.assertEqual(learner.user_type, "Website User")
		frappe.local.form_dict = frappe._dict()

		with patch.dict(frappe.conf, {"block_endpoints": 1}), self.set_user(learner.name):
			set_request(method="POST", path="/api/v2/mcp")
			authenticate()

			set_request(method="GET", path="/api/v2/document/LMS Course")
			with self.assertRaises(frappe.PermissionError):
				authenticate()

	def test_a_learner_on_mcp_is_offered_no_tools_that_call_methods(self):
		"""`block_endpoints` limits the methods a learner may call. The MCP path is open to them
		because it offers them documents only, which the list already allows through frappe.client."""
		from frappe.mcp import tools

		learner = frappe.get_doc(
			{"doctype": "User", "email": "mcp-tools@example.test", "first_name": "Learner"}
		).insert()
		with self.set_user(learner.name):
			offered = {tool["name"] for tool in tools.definitions()}

		self.assertIn("list_documents", offered)
		self.assertFalse(offered & {"call_method", "call_document_method"})
