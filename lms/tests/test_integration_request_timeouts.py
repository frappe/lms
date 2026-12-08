# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""Regression: Zoom and Unsplash calls had no timeout, so a stalled upstream held
the web worker until gunicorn killed it. Guards that each call passes `timeout`."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase

from lms.lms.services.conferencing import REQUEST_TIMEOUT_SECONDS, ZoomService

SERVICE_REQUESTS = "lms.lms.services.conferencing.requests"


class TestZoomRequestTimeouts(UnitTestCase):
	def zoom(self) -> ZoomService:
		"""A service on an in-memory account, so no Zoom Settings row is needed."""
		service = ZoomService.__new__(ZoomService)
		service.account = "any-account"
		service.settings = frappe._dict(
			enabled=1, account_id="acct", client_id="cid", get_password=lambda **kwargs: "secret"
		)
		service.headers = {}
		return service

	def test_every_zoom_call_passes_the_shared_timeout(self):
		response = MagicMock(
			status_code=200, ok=True, **{"json.return_value": {"access_token": "tok", "participants": []}}
		)
		live_class = frappe._dict(
			title="Class", date="2026-08-04", time="10:00:00", duration=30, meeting_id="1"
		)
		calls = {
			"token": ("post", lambda zoom: zoom.get_access_token()),
			"meeting": ("post", lambda zoom: zoom.create_meeting(live_class)),
			"delete": ("delete", lambda zoom: zoom.delete_meeting(live_class)),
			"attendance": ("get", lambda zoom: zoom.get_participants("abc/==")),
		}
		for name, (verb, call) in calls.items():
			with (
				self.subTest(call=name),
				patch(f"{SERVICE_REQUESTS}.{verb}", return_value=response) as request,
			):
				try:
					call(self.zoom())
				except frappe.ValidationError:
					pass  # create_meeting wants a 201; the request was still made
				self.assertEqual(request.call_args.kwargs["timeout"], REQUEST_TIMEOUT_SECONDS)


class TestUnsplashRequestTimeout(UnitTestCase):
	def test_unsplash_request_passes_timeout(self):
		from lms.unsplash import make_unsplash_request

		# unsplash.py imports requests inside the function, so patch it at source.
		with (
			patch("frappe.db.get_single_value", return_value="access-key"),
			patch("lms.unsplash.get_decrypted_password", return_value="access-key"),
			patch(
				"requests.get",
				return_value=MagicMock(raise_for_status=lambda: None, json=lambda: {"results": []}),
			) as mock_get,
		):
			make_unsplash_request("/photos")

		self.assertIn("timeout", mock_get.call_args.kwargs)

	def test_unconfigured_site_makes_no_request(self):
		from lms.unsplash import make_unsplash_request

		with (
			patch("frappe.db.get_single_value", return_value=None),
			patch("requests.get") as mock_get,
		):
			self.assertIsNone(make_unsplash_request("/photos"))

		mock_get.assert_not_called()
