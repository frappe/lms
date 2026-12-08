from unittest.mock import patch

import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.unsplash import get_photos


class TestUnsplashPhotos(BaseTestUtils):
	"""Unsplash needs an access key that most sites never set; the picker then gets an empty list."""

	def setUp(self):
		super().setUp()
		self.original_key = frappe.db.get_single_value("LMS Settings", "unsplash_access_key")
		frappe.db.set_single_value("LMS Settings", "unsplash_access_key", "")
		self.clear_cache()

	def tearDown(self):
		frappe.db.set_single_value("LMS Settings", "unsplash_access_key", self.original_key)
		self.clear_cache()
		super().tearDown()

	def clear_cache(self):
		for keyword in ("", "mountain"):
			frappe.cache.delete_value(f"unsplash_photos:{keyword}")

	def test_returns_empty_list_when_unconfigured(self):
		for keyword in ("mountain", None):
			with self.subTest(keyword=keyword):
				self.assertEqual(get_photos(keyword), [])

	def test_empty_result_is_not_cached(self):
		"""A site that adds the access key later must not keep serving the empty list."""
		get_photos()
		self.assertFalse(frappe.cache.get_value("unsplash_photos:"))

	def test_a_keyword_search_is_cached(self):
		"""E-16: each search spends one request of the site's key."""
		photos = [{"id": "a"}]
		with patch("lms.unsplash.get_by_keyword", return_value=photos) as search:
			self.assertEqual(get_photos(" Mountain "), photos)
			self.assertEqual(get_photos("mountain"), photos)
		search.assert_called_once_with("mountain")

	def test_the_key_is_stored_encrypted(self):
		settings = frappe.get_single("LMS Settings")
		settings.unsplash_access_key = "secret-key"
		settings.save()
		self.assertNotEqual(frappe.db.get_single_value("LMS Settings", "unsplash_access_key"), "secret-key")
		with patch("requests.get") as get:
			get.return_value.json.return_value = []
			get_photos()
		self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Client-ID secret-key")
