import socket
from io import BytesIO
from unittest.mock import patch

import frappe
import requests
from frappe.tests import UnitTestCase
from requests.adapters import HTTPAdapter

from lms.lms.ai import public_web


def resolves_to(ip: str):
	return patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))])


class TestPublicWeb(UnitTestCase):
	def test_an_internal_address_is_refused(self):
		for ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "100.64.0.1"):
			with self.subTest(ip=ip), resolves_to(ip), patch.object(HTTPAdapter, "send") as send:
				with self.assertRaises(frappe.ValidationError):
					public_web.get_final_address("https://example.com/")
				send.assert_not_called()

	def test_only_web_addresses_are_accepted(self):
		for address in ("ftp://example.com/x", "https:example.com", "https://example..com"):
			with self.subTest(address=address), self.assertRaises(frappe.ValidationError):
				public_web.get_final_address(address)

	def test_a_redirect_is_followed_to_public_addresses_alone(self):
		def lookup(host, *args, **kwargs):
			ip = "10.0.0.5" if host == "inside.example.com" else "93.184.216.34"
			return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

		def send(request, **kwargs):
			response = requests.Response()
			response.request, response.url, response.raw = request, request.url, BytesIO()
			response.status_code = 302 if request.url in leads_to else 200
			response.headers["Location"] = leads_to.get(request.url, "")
			return response

		old, new = "https://example.com/old", "https://docs.example.com/new"
		with (
			patch("socket.getaddrinfo", side_effect=lookup),
			patch.object(HTTPAdapter, "send", side_effect=send),
		):
			leads_to = {old: new}
			self.assertEqual(public_web.get_final_address(old), new)
			leads_to = {old: "https://inside.example.com/"}
			with self.assertRaises(frappe.ValidationError):
				public_web.get_final_address(old)
