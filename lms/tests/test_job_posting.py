# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""Who may post a job, and what a job post and a report of one send out."""

import json
from unittest.mock import patch

import frappe
import frappe.client
from frappe.utils import set_request
from frappe.website.doctype.web_form.web_form import accept

from lms.job.doctype.job_opportunity.job_opportunity import report
from lms.lms import api
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0 import remove_job_application_shares

PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


class TestJobPosting(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=6)
		cls.poster, cls.moderator = (
			cls._create_user(f"jp-{label}-{cls.hash}@example.com", "Jo", label, [role]).name
			for label, role in (("poster", "LMS Student"), ("moderator", "Moderator"))
		)

	def setUp(self):
		super().setUp()
		self._set_posting(1)
		self.addCleanup(frappe.set_user, "Administrator")

	def _set_posting(self, value):
		frappe.db.set_single_value("LMS Settings", "allow_job_posting", value)

	def _job(self, **fields):
		return frappe.get_doc(
			{
				"doctype": "Job Opportunity",
				"job_title": f"Job {frappe.generate_hash(length=6)}",
				"location": "Remote",
				"country": "India",
				"type": "Full Time",
				"description": "A job.",
				"company_name": "Acme",
				"company_website": "https://example.com",
				"company_email_address": "jobs@example.com",
				"company_logo": "https://example.com/logo.png",
				**fields,
			}
		)

	def test_with_posting_off_a_learner_only_closes_their_post(self):
		frappe.set_user(self.poster)
		job = self._job().insert()
		self._set_posting(0)

		with self.assertRaises(frappe.PermissionError):
			self._job().insert()
		job.job_title = "Renamed"
		with self.assertRaises(frappe.PermissionError):
			job.save()
		job.reload()
		job.status = "Closed"
		job.save()
		job.status = "Open"
		with self.assertRaises(frappe.PermissionError):
			job.save()

	def test_with_posting_off_a_moderator_still_edits_a_post(self):
		job = self._job().insert()
		self._set_posting(0)
		frappe.set_user(self.moderator)
		job.job_title = "Renamed"
		# nosemgrep: lms-unjustified-ignore-permissions - Moderator has no DocPerm row here; only the setting is under test
		job.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Job Opportunity", job.name, "job_title"), "Renamed")

	def _web_form_values(self, **fields):
		job = self._job(**{"company_logo": f"logo.png,data:image/png;base64,{PIXEL}", **fields})
		return json.dumps(
			{**job.as_dict(no_nulls=True), "application_link": "https://example.com"}, default=str
		)

	def test_the_web_form_asks_for_what_the_app_asks_for(self):
		self.addCleanup(frappe.flags.pop, "in_web_form", None)
		frappe.set_user(self.poster)
		self.assertTrue(accept("job-opportunity", self._web_form_values()).name)
		for missing in ("country", "company_email_address"):
			with self.subTest(missing=missing), self.assertRaises(frappe.MandatoryError):
				# Frappe 15 skips the mandatory check when the form carries a file.
				accept(
					"job-opportunity",
					self._web_form_values(**{missing: None, "company_logo": "https://example.com/logo.png"}),
				)

	def test_the_web_form_needs_the_right_to_post(self):
		self.addCleanup(frappe.flags.pop, "in_web_form", None)
		frappe.get_doc("User", self.poster).remove_roles("LMS Student")
		frappe.set_user(self.poster)
		with self.assertRaises(frappe.PermissionError):
			accept("job-opportunity", self._web_form_values(company_logo="https://example.com/logo.png"))

	def _start_request(self, method="frappe.client.insert"):
		"""The limiter counts only inside a request."""
		set_request(method="POST", path=f"/api/method/{method}")
		self.addCleanup(delattr, frappe.local, "request")
		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		frappe.local.form_dict = frappe._dict(cmd=method)

	def test_a_learner_posts_at_most_three_jobs_an_hour(self):
		frappe.set_user(self.poster)
		self._start_request()
		for _post in range(3):
			self._job().insert()
		with self.assertRaises(frappe.RateLimitExceededError):
			self._job().insert()

	def test_reports_are_limited_for_each_user_and_need_a_job(self):
		jobs = [self._job().insert().name for _job in range(6)]
		frappe.set_user(self.poster)
		self._start_request("lms.job.doctype.job_opportunity.job_opportunity.report")
		with patch("frappe.sendmail") as sendmail:
			with self.assertRaises(frappe.DoesNotExistError):
				report("no-such-job", "Spam")
			for job in jobs[:4]:
				report(job, "Spam")
			with self.assertRaises(frappe.RateLimitExceededError):
				report(jobs[5], "Spam")
		self.assertEqual(sendmail.call_count, 4)

	def test_a_report_shows_the_reason_as_text(self):
		job = self._job().insert().name
		frappe.set_user(self.poster)
		with patch("frappe.sendmail") as sendmail:
			report(job, "<b>Fake</b> & old")
		args = sendmail.call_args.kwargs
		body = frappe.render_template(f"lms/templates/emails/{args['template']}.html", args["args"])
		self.assertIn("&lt;b&gt;Fake&lt;/b&gt; &amp; old", body)

	def test_a_report_links_to_the_configured_site(self):
		job = self._job().insert().name
		set_request(method="POST", path="/", base_url="https://elsewhere.example")
		self.addCleanup(delattr, frappe.local, "request")
		frappe.set_user(self.poster)
		with patch("frappe.sendmail") as sendmail:
			report(job, "Spam")
		job_url = sendmail.call_args.kwargs["args"]["job_url"]
		self.assertIn(frappe.local.site, job_url)
		self.assertTrue(job_url.endswith(f"/app/job-opportunity/{job}"))

	def _apply(self, job):
		frappe.set_user("Administrator")
		applicant = self._create_user(
			f"jp-applicant-{frappe.generate_hash(length=6)}@example.com", "Ann", "Applicant", ["LMS Student"]
		).name
		frappe.set_user(applicant)
		resume = frappe.get_doc(
			{"doctype": "File", "file_name": f"{applicant}.txt", "content": "My resume", "is_private": 1}
		).insert()
		return frappe.get_doc(
			{"doctype": "LMS Job Application", "job": job, "user": applicant, "resume": resume.file_url}
		).insert()

	def test_a_poster_reads_applications_only_through_learning(self):
		frappe.set_user(self.poster)
		job = self._job().insert().name
		application = self._apply(job)
		self._apply(job)
		username = frappe.db.get_value("User", application.user, "username")

		for reader in (self.poster, self.moderator):
			with self.subTest(reader=reader):
				frappe.set_user(reader)
				self.assertEqual(len(api.get_job_applications({"job": job})), 2)
				self.assertEqual(api.get_job_applications_count({"job": job}), 2)
				found = api.get_job_applications({"job": job, "search": username})
				self.assertEqual([row.name for row in found], [application.name])
				api.download_resume(application.name)
				self.assertEqual(frappe.local.response.filecontent, b"My resume")

		frappe.set_user(self.poster)
		self.assertFalse(frappe.client.get_list("LMS Job Application", filters={"job": job}))
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get("LMS Job Application", application.name)

	def test_a_system_manager_reads_the_applications(self):
		application = self._apply(self._job().insert().name)
		frappe.set_user("Administrator")
		manager = self._create_user(
			f"jp-manager-{self.hash}@example.com", "Sam", "Manager", ["System Manager"]
		).name
		frappe.set_user(manager)
		self.assertEqual(len(api.get_job_applications({"job": application.job})), 1)
		api.download_resume(application.name)
		self.assertEqual(frappe.local.response.filecontent, b"My resume")

	def test_the_patch_keeps_shares_made_by_hand(self):
		frappe.set_user(self.poster)
		application = self._apply(self._job().insert().name)
		frappe.set_user("Administrator")
		for user in (self.poster, self.moderator):
			frappe.share.add_docshare("LMS Job Application", application.name, user, read=1)
		remove_job_application_shares.execute()
		self.assertEqual(
			frappe.get_all("DocShare", {"share_name": application.name}, pluck="user"), [self.moderator]
		)

	def test_only_the_poster_reads_the_applications(self):
		job = self._job().insert().name
		application = self._apply(job)
		frappe.set_user(self.poster)
		for read in (
			lambda: api.get_job_applications({"job": job}),
			lambda: api.get_job_applications_count({"job": job}),
			lambda: api.get_job_applications({"job": ["like", "%"]}),
			lambda: api.download_resume(application.name),
		):
			with self.assertRaises(frappe.PermissionError):
				read()
