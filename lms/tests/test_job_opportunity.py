from unittest.mock import patch

import frappe

from lms.job.doctype.job_opportunity import job_opportunity
from lms.lms.test_helpers import BaseTestUtils


class TestJobOpportunity(BaseTestUtils):
	def _post_job(self, job_title, company_name, **fields):
		return frappe.get_doc(
			{
				"doctype": "Job Opportunity",
				**fields,
				"job_title": job_title,
				"location": "Remote",
				"type": "Full Time",
				"description": "A job.",
				"company_name": company_name,
				"company_website": "https://example.com",
				"company_email_address": "jobs@example.com",
				"company_logo": "https://example.com/logo.png",
				"country": frappe.db.get_value("Country", {}, "name"),
			}
		).insert()

	def test_a_repeated_title_and_company_gets_a_suffixed_name(self):
		"""autoname deduped the slug against LMS Course, so a second job with the same
		title and company raised DuplicateEntryError. Guards the -2 suffix."""
		suffix = frappe.generate_hash(length=6)
		first = self._post_job(f"Consultant {suffix}", "Acme")
		second = self._post_job(f"Consultant {suffix}", "Acme")

		self.assertEqual(first.name, f"consultant-{suffix}-acme")
		self.assertEqual(second.name, f"consultant-{suffix}-acme-2")

	def test_job_posting_switched_off_refuses_a_learner(self):
		"""allow_job_posting only hid the New button; REST still posted."""
		student = self._create_user(
			f"job-off-{frappe.generate_hash(length=6)}@example.com", "Job", "Off", ["LMS Student"]
		)
		frappe.db.set_single_value("LMS Settings", "allow_job_posting", 0)
		frappe.set_user(student.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				self._post_job("Hiring", "Acme")
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(self._post_job("Hiring", "Acme").name)

	def test_the_description_is_sanitised_even_when_it_parses_as_json(self):
		job = self._post_job("Sanitised", "Acme", description='"<img src=x onerror=alert(1)>"')
		self.assertNotIn("onerror", job.description)

	def test_expired_posts_leave_search_when_they_close(self):
		"""The daily close used db.set_value, which skips the search index update."""
		job = self._post_job("Old", "Acme")
		frappe.db.set_value("Job Opportunity", job.name, "creation", "2020-01-01")
		with patch.object(job_opportunity, "update_doc_index") as update_doc_index:
			job_opportunity.update_job_openings()
		self.assertEqual(frappe.db.get_value("Job Opportunity", job.name, "status"), "Closed")
		indexed = {call.args[0].name for call in update_doc_index.call_args_list}
		self.assertIn(job.name, indexed)
