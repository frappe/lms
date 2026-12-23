import socket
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
			with self.subTest(ip=ip), resolves_to(ip), self.assertRaises(frappe.ValidationError):
				public_web.get_public_ip("https://example.com/")

	def test_the_request_goes_to_the_checked_address(self):
		sent = []
		response = requests.Response()
		response.status_code = 200

		def send(request, *args):
			sent.append(request)
			return response

		with resolves_to("93.184.216.34"), patch.object(HTTPAdapter, "send", side_effect=send):
			public_web.fetch("GET", "https://example.com/page")
			# A later lookup that answers otherwise changes nothing: the address is pinned.
			with resolves_to("127.0.0.1"):
				adapter = public_web.PinnedAdapter("93.184.216.34")
				adapter.send(requests.Request("GET", "https://example.com/x").prepare())
		self.assertEqual(
			[request.url for request in sent], ["https://93.184.216.34/page", "https://93.184.216.34/x"]
		)
		self.assertEqual(sent[0].headers["Host"], "example.com")
		self.assertEqual(adapter.poolmanager.connection_pool_kw["server_hostname"], "example.com")
