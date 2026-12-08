# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe
from frappe.utils import nowdate

from lms.demo.demo_data import clear_demo_data, create_demo_data
from lms.lms.catalog import get_batch_categories, get_course_categories
from lms.lms.test_helpers import BaseTestUtils


class TestTabCategories(BaseTestUtils):
	"""The category chips of a list show what the current tab holds, not every category."""

	def setUp(self):
		super().setUp()
		clear_demo_data()
		self.admin = self._create_user("chips.admin@example.com", "Chips", "Admin", ["Moderator"])
		# The example batch is in Security and started a week ago: in progress, not upcoming.
		create_demo_data({"email": self.admin.email})
		frappe.set_user(self.admin.email)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _values(self, options: list) -> list:
		return [option["value"] for option in options if option["value"]]

	def test_an_upcoming_tab_has_no_category_of_a_running_batch(self):
		upcoming = get_batch_categories({"published": 1, "start_date": [">", nowdate()]})
		running = get_batch_categories({"published": 1, "start_date": ["<=", nowdate()]})
		self.assertNotIn("Security", self._values(upcoming))
		self.assertIn("Security", self._values(running))

	def test_a_drafts_tab_has_no_category_of_a_published_course(self):
		self.assertIn("Security", self._values(get_course_categories({"published": 1})))
		self.assertNotIn("Security", self._values(get_course_categories({"published": 0})))

	def test_without_filters_every_published_category_is_listed(self):
		self.assertIn("Security", self._values(get_batch_categories()))
