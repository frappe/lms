"""A Frappe Cloud trial admin can email Frappe support what went wrong, with the site details,
and no other site or user can."""

from contextlib import ExitStack
from unittest.mock import patch

import frappe

from lms.lms.trial_feedback import SUPPORT_EMAIL, can_email_support, email_support, is_local_site
from lms.tests.test_helpers import BaseTestUtils

MODULE = "lms.lms.trial_feedback"
SELF_HOSTED = {"fc_communication_secret": None, "pilot_endpoint": None, "pilot_auth_token": None}
ON_FC = {**SELF_HOSTED, "fc_communication_secret": "secret"}


class TestTrialFeedback(BaseTestUtils):
	def site(self, conf=ON_FC, local=False, email=True):
		stack = ExitStack()
		stack.enter_context(patch.dict(frappe.conf, conf))
		stack.enter_context(patch(f"{MODULE}.is_local_site", return_value=local))
		stack.enter_context(patch(f"{MODULE}.can_send_email", return_value=email))
		return stack

	def test_only_a_cloud_site_with_outgoing_email_can_email_support(self):
		with self.site():
			self.assertTrue(can_email_support())
		with self.site(conf=SELF_HOSTED):
			self.assertFalse(can_email_support())
		with self.site(local=True):
			self.assertFalse(can_email_support())
		with self.site(email=False):
			self.assertFalse(can_email_support())

	def test_a_localhost_site_is_local(self):
		for site, local in (("school.localhost", True), ("localhost", True), ("school.frappe.cloud", False)):
			with patch.object(frappe.local, "site", site):
				self.assertEqual(is_local_site(), local, site)

	def test_only_a_system_manager_can_email_support(self):
		frappe.set_user("Guest")
		try:
			with self.site(), self.assertRaises(frappe.PermissionError):
				can_email_support()
		finally:
			frappe.set_user("Administrator")

	def test_email_carries_the_issue_and_site_details(self):
		with self.site(), patch("frappe.sendmail") as sendmail:
			email_support("<p>Quiz <b>broke</b> on submit</p><script>alert(1)</script>")
		kwargs = sendmail.call_args.kwargs
		self.assertEqual(kwargs["recipients"], [SUPPORT_EMAIL])
		self.assertEqual(kwargs["reply_to"], frappe.db.get_value("User", "Administrator", "email"))
		self.assertIn(frappe.local.site, kwargs["subject"])
		self.assertIn("Quiz <b>broke</b> on submit", kwargs["content"])
		self.assertNotIn("<script", kwargs["content"])
		self.assertIn(frappe.local.site, kwargs["content"])
		self.assertIn(frappe.__version__, kwargs["content"])

	def test_a_pasted_screenshot_travels_inside_the_email(self):
		screenshot = frappe.get_doc(
			{"doctype": "File", "file_name": "issue-shot.png", "is_private": 1, "content": b"\x89PNG shot"}
		).insert()
		with self.site(), patch("frappe.sendmail") as sendmail:
			email_support(f'<p>See this</p><img src="{screenshot.file_url}">')
		kwargs = sendmail.call_args.kwargs
		self.assertEqual(kwargs["inline_images"][0]["filecontent"], b"\x89PNG shot")
		self.assertIn(f'embed="{screenshot.file_url}"', kwargs["content"])
		self.assertNotIn("src=", kwargs["content"])

	def test_refuses_a_site_that_cannot_email_support(self):
		with self.site(conf=SELF_HOSTED), patch("frappe.sendmail") as sendmail:
			with self.assertRaises(frappe.PermissionError):
				email_support("Broken")
		sendmail.assert_not_called()

	def test_refuses_an_empty_issue(self):
		with self.site(), patch("frappe.sendmail") as sendmail:
			with self.assertRaises(frappe.ValidationError):
				email_support("<p> </p>")
		sendmail.assert_not_called()
