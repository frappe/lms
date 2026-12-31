from unittest.mock import patch

import frappe
import frappe.client

from lms.lms.api import get_unsplash_photos
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0.encrypt_unsplash_access_key import execute

KEY = "unsplash-test-key"


class TestUnsplashAccessKey(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.cache.delete_value("unsplash_photos")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.cache.delete_value("unsplash_photos")
		super().tearDown()

	def _stored(self):
		return frappe.db.get_single_value("LMS Settings", "unsplash_access_key", cache=False)

	def _assert_photos_use_the_key(self):
		with patch("requests.get") as get:
			get.return_value.json.return_value = []
			get_unsplash_photos()
		self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], f"Client-ID {KEY}")

	def test_the_key_is_stored_encrypted_and_survives_other_changes(self):
		settings = frappe.get_doc("LMS Settings")
		settings.unsplash_access_key = KEY
		settings.save()
		self.assertNotIn(KEY, self._stored())

		moderator = self._create_user(
			f"unsplash-{frappe.generate_hash(length=6)}@example.com", "Unsplash", "Mod", ["Moderator"]
		)
		frappe.set_user(moderator.name)
		loaded = frappe.client.get("LMS Settings", "LMS Settings")
		self.assertNotIn(KEY, str(loaded))
		frappe.client.set_value(
			"LMS Settings",
			"LMS Settings",
			{"contact_us_url": "https://example.com", "unsplash_access_key": loaded["unsplash_access_key"]},
		)

		self._assert_photos_use_the_key()

	def test_the_patch_encrypts_a_key_stored_as_text_once(self):
		frappe.db.set_single_value("LMS Settings", "unsplash_access_key", KEY)

		execute()
		execute()

		self.assertEqual(set(self._stored()), {"*"})
		self._assert_photos_use_the_key()

	def test_the_patch_leaves_a_site_without_a_key_alone(self):
		frappe.db.set_single_value("LMS Settings", "unsplash_access_key", "")
		execute()
		self.assertFalse(self._stored())
