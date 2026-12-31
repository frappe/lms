# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe

from lms.lms.api import get_certified_participants, get_job_opportunities
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import MAX_PAGE_LENGTH


class TestListPageSize(BaseTestUtils):
	def test_jobs_come_in_pages_of_a_bounded_size(self):
		for _job in range(MAX_PAGE_LENGTH + 1):
			self._insert_raw(
				"Job Opportunity", job_title="Job", company_name="Acme", status="Open", description="A job"
			)
		self._assert_bounded(get_job_opportunities)

	def test_certified_participants_come_in_pages_of_a_bounded_size(self):
		for number in range(MAX_PAGE_LENGTH + 1):
			member = f"page-size-{number}@example.com"
			self._insert_raw("User", name=member, email=member, first_name="Page", enabled=1)
			self._insert_raw(
				"LMS Certificate", member=member, course="any", issue_date="2026-01-01", published=1
			)
		self._assert_bounded(get_certified_participants)

	def _assert_bounded(self, endpoint):
		for asked, returned in ((100000, MAX_PAGE_LENGTH), (0, 40)):
			with self.subTest(asked=asked):
				self.assertEqual(len(endpoint(page_length=asked)), returned)
				self.assertEqual(len(endpoint(limit_start=-1, limit_page_length=asked)), returned)

	def _insert_raw(self, doctype, **fields):
		doc = frappe.get_doc({"doctype": doctype, **fields})
		doc.name = fields.get("name") or frappe.generate_hash(length=10)
		doc.db_insert()
