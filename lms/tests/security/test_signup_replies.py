# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import json
from unittest.mock import patch

import frappe
from frappe.core.doctype.activity_log.activity_log import ActivityLog
from frappe.deferred_insert import insert_record
from frappe.utils import set_request

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import sign_up, validate_signup_form

OUTGOING = "frappe.email.doctype.email_account.email_account.EmailAccount.find_default_outgoing"


class TestSignupReplies(BaseTestUtils):
	"""A guest signing up learns nothing about other accounts: every address gets
	the same reply, whether it is new, registered or disabled."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.hash = hash
		cls.enabled = cls._create_user(f"su-enabled-{hash}@example.com", "Ena", "Bled", ["LMS Student"]).name
		cls.disabled = cls._create_user(
			f"su-disabled-{hash}@example.com", "Dis", "Abled", ["LMS Student"]
		).name
		frappe.db.set_value("User", cls.disabled, "enabled", 0)

	def setUp(self):
		super().setUp()
		self._set_signup_disabled(0)
		frappe.set_user("Guest")
		patcher = patch.object(ActivityLog, "deferred_insert", autospec=True)
		self.log = patcher.start()
		self.addCleanup(patcher.stop)

	def _set_signup_disabled(self, value):
		frappe.db.set_single_value("Website Settings", "disable_signup", value)
		frappe.clear_document_cache("Website Settings", "Website Settings")
		# get_website_settings reads it through client_cache, whose local copy is
		# dropped only when Redis's invalidation message is handled, which can come
		# after the next read once another test has changed the setting.
		# v15 has no client_cache; clear_document_cache above is enough there.
		if hasattr(frappe, "client_cache"):
			frappe.client_cache.delete_value(
				frappe.get_document_cache_key("Website Settings", "Website Settings")
			)
		# get_website_settings keeps its own copy for the life of the process.
		if hasattr(frappe.local, "website_settings"):
			del frappe.local.website_settings

	def _sign_up(self, email):
		return sign_up(email, "Some One", True, "")

	def _replies(self):
		return {
			"new": self._sign_up(f"su-new-{frappe.generate_hash(length=6)}@example.com"),
			"registered": self._sign_up(self.enabled),
			"registered, with a space": self._sign_up(f" {self.enabled.upper()}"),
			"disabled": self._sign_up(self.disabled),
		}

	def test_every_address_gets_the_same_reply_with_mail(self):
		with patch(OUTGOING, return_value=frappe._dict(name="Outgoing")), patch("frappe.sendmail"):
			replies = self._replies()
		self.assertEqual(len(set(replies.values())), 1, replies)
		self.assertEqual(replies["new"][0], 1)

	def test_every_address_gets_the_same_reply_without_mail(self):
		with patch(OUTGOING, return_value=None):
			replies = self._replies()
		self.assertEqual(len(set(replies.values())), 1, replies)
		self.assertEqual(replies["new"][0], 2)

	def test_the_reply_names_no_account_state(self):
		with patch(OUTGOING, return_value=None):
			for reply in self._replies().values():
				self.assertNotIn("Registered", reply[1])
				self.assertNotIn("disabled", reply[1])

	def test_a_refused_form_is_refused_whatever_the_address(self):
		for name, category in (("", ""), (" ", ""), ("x" * 131, ""), ("Some One", "No Such Category")):
			for email in (self.enabled, f"su-new-{frappe.generate_hash(length=6)}@example.com"):
				with self.subTest(name=name, email=email), self.assertRaises(frappe.ValidationError):
					sign_up(email, name, True, category)

	def test_two_people_with_the_longest_name_can_sign_up(self):
		for _ in range(2):
			email = f"su-long-{frappe.generate_hash(length=6)}@example.com"
			sign_up(email, "x" * 130, True, "")
			self.assertTrue(frappe.db.exists("User", {"email": email}))

	def test_a_site_without_a_blank_category_does_not_require_one(self):
		with patch.object(type(frappe.get_meta("User")), "get_options", return_value="Student\nTeacher"):
			self.assertEqual(validate_signup_form("Some One", ""), "Some One")
			with self.assertRaises(frappe.ValidationError):
				validate_signup_form("Some One", "No Such Category")

	def test_an_existing_address_gets_no_mail_and_no_new_user(self):
		"""No reset link either: that would let the sign-up limit, far looser than
		the reset limit, flood an inbox and rotate the owner's reset key."""
		before = frappe.db.count("User")
		with (
			patch(OUTGOING, return_value=frappe._dict(name="Outgoing")),
			patch("frappe.sendmail") as sendmail,
		):
			self._sign_up(self.enabled)
			self._sign_up(self.disabled)
		sendmail.assert_not_called()
		self.assertEqual(frappe.db.count("User"), before)

	def test_a_new_address_creates_the_user(self):
		email = f"su-created-{self.hash}@example.com"
		with patch(OUTGOING, return_value=None):
			self._sign_up(email)
		self.assertTrue(frappe.db.exists("User", email))

	def test_the_hourly_cap_answers_before_the_lookup(self):
		with (
			patch("frappe.db.get_creation_count", return_value=10**6),
			patch("frappe.db.get") as lookup,
		):
			with self.assertRaises(frappe.RateLimitExceededError):
				self._sign_up(self.enabled)
			lookup.assert_not_called()

	def test_sign_up_refused_when_disabled(self):
		self._set_signup_disabled(1)
		with self.assertRaises(frappe.ValidationError):
			self._sign_up(f"su-off-{self.hash}@example.com")

	def _as_request(self):
		"""The limiter counts only inside a request; a sign-up page call is one."""
		set_request(method="POST", path="/api/method/lms.lms.user.sign_up")
		self.addCleanup(delattr, frappe.local, "request")
		patcher = patch.object(frappe.local, "request_ip", f"10.0.0.{frappe.generate_hash(length=6)}")
		patcher.start()
		self.addCleanup(patcher.stop)

	def _logged(self, *emails):
		"""The entries that signing up `emails` puts in the Activity Log, refusals included."""
		for email in emails:
			try:
				self._sign_up(email)
			except frappe.ValidationError:
				pass
		return [call.args[0] for call in self.log.call_args_list]

	def test_an_address_signs_up_ten_times_an_hour(self):
		"""Nothing of the limit is patched: version-16 once read it from a field it does not have."""
		self._as_request()
		with patch(OUTGOING, return_value=None):
			for _attempt in range(10):
				self._sign_up(self.enabled)
			new = f"su-late-{frappe.generate_hash(length=6)}@example.com"
			# The same answer for both, or the limit would tell which address has an account.
			for email in (self.enabled, new):
				with self.subTest(email=email), self.assertRaises(frappe.RateLimitExceededError):
					self._sign_up(email)

	def test_refused_sign_ups_count_as_attempts(self):
		self._as_request()
		self._set_signup_disabled(1)
		for _attempt in range(30):
			with self.assertRaisesRegex(frappe.ValidationError, "disabled"):
				self._sign_up(self.enabled)
		with self.assertRaises(frappe.RateLimitExceededError):
			self._sign_up(self.enabled)

	def test_a_site_can_raise_the_limit(self):
		self._as_request()
		with patch(OUTGOING, return_value=None), patch.dict(frappe.local.conf, lms_signups_per_hour=11):
			for _attempt in range(11):
				self._sign_up(self.enabled)
			with self.assertRaises(frappe.RateLimitExceededError):
				self._sign_up(self.enabled)

	def test_sign_ups_are_logged_with_the_address(self):
		self._as_request()
		email = f"su-logged-{frappe.generate_hash(length=6)}@example.com"
		with patch(OUTGOING, return_value=None):
			new, existing = self._logged(email, self.enabled)
		self.assertEqual((new.status, existing.status), ("Success", "Failed"))
		self.assertEqual(new.user, frappe.db.get_value("User", {"email": email}))
		self.assertEqual(new.ip_address, frappe.local.request_ip)

	def test_a_queued_entry_can_be_saved(self):
		"""The scheduler only writes to a log file when it cannot save one."""
		self._as_request()
		with patch(OUTGOING, return_value=None):
			(entry,) = self._logged(self.enabled)
		row = json.loads(frappe.as_json(entry.get_valid_dict(convert_dates_to_str=True, ignore_virtual=True)))
		frappe.set_user("Administrator")
		insert_record(row, "Activity Log")
		(saved,) = frappe.get_all(
			"Activity Log", {"ip_address": frappe.local.request_ip}, ["name", "user", "status"]
		)
		self.addCleanup(frappe.delete_doc, "Activity Log", saved.name, force=True)
		self.assertEqual((saved.user, saved.status), (self.enabled, "Failed"))

	def test_a_refusal_is_logged_without_the_email(self):
		self._as_request()
		self._set_signup_disabled(1)
		(entry,) = self._logged("someone@example.com")
		self.assertEqual(entry.status, "Failed")
		self.assertIn("s***@example.com: Sign Up is disabled", entry.subject)

	def test_a_malformed_email_is_refused_uncounted_and_masked(self):
		self._as_request()
		quoted = f"o'neil{frappe.generate_hash(length=6)}@example"
		with patch(OUTGOING, return_value=None):
			for email in (quoted, "Jane <jane@example>") * 5:
				(*_, entry) = self._logged(email)
				self.assertEqual(entry.status, "Failed")
				self.assertNotIn("neil", entry.subject)
				self.assertNotIn("jane", entry.subject)
			self.assertEqual(self._sign_up(self.enabled)[0], 2)

	def test_a_malformed_redirect_is_refused_whatever_the_address(self):
		self._as_request()
		for email in (self.enabled, f"su-new-{frappe.generate_hash(length=6)}@example.com"):
			with self.subTest(email=email), patch(OUTGOING, return_value=None):
				with self.assertRaises(ValueError):
					sign_up(email, "Some One", True, "", redirect_to="http://[")

	def test_a_sign_up_that_loses_the_race_gets_the_same_reply(self):
		"""The lookup misses the winner, so Frappe's own insert refuses this one."""
		self._as_request()
		frappe.clear_messages()
		with (
			patch(OUTGOING, return_value=None),
			patch("frappe.db.get", return_value=None),
			patch("frappe.db.rollback"),
		):
			reply = self._sign_up(self.enabled)
		self.assertEqual(reply[0], 2)
		self.assertFalse(frappe.get_message_log())
		entry = self.log.call_args.args[0]
		self.assertEqual(
			(entry.status, entry.subject), ("Failed", "Sign-up refused: the address has an account")
		)

	def test_a_name_with_no_usable_characters_still_gets_a_username(self):
		email = f"su-name-{frappe.generate_hash(length=6)}@example.com"
		with patch(OUTGOING, return_value=None):
			sign_up(email, "@@@@", True, "")
		self.assertTrue(frappe.db.get_value("User", {"email": email}, "username"))

	def test_frappes_own_sign_up_is_this_one(self):
		"""The limits, the log and the reply would otherwise not hold for a direct call."""
		for path in ("frappe.core.doctype.user.user.sign_up", "frappe.core.doctype.user.test_user.sign_up"):
			self.assertEqual(frappe.override_whitelisted_method(path), f"{sign_up.__module__}.sign_up")
		self._as_request()
		email = f"su-core-{frappe.generate_hash(length=6)}@example.com"
		with patch(OUTGOING, return_value=None):
			sign_up(email=email, full_name="Some One", redirect_to="/courses")
		user = frappe.db.get_value("User", {"email": email})
		self.addCleanup(frappe.cache.hdel, "redirect_after_login", user)
		self.assertTrue(frappe.cache.hget("redirect_after_login", user).endswith("/courses"))

	def test_the_limit_is_logged_once_an_hour_for_each_address(self):
		self._as_request()
		with patch(OUTGOING, return_value=None):
			entries = self._logged(*[self.enabled] * 20)
		self.assertEqual(len(entries), 11)
