# Copyright (c) 2026, FOSS United and Contributors
# See license.txt

import os
from io import BytesIO
from unittest.mock import MagicMock, patch

import frappe
from pypdf import PdfWriter

from lms.job.doctype.job_opportunity import job_opportunity
from lms.job.doctype.job_opportunity.job_opportunity import (
	get_job_details,
	get_job_form,
	get_job_opportunities,
	get_job_opportunities_count,
	save_job_opportunity,
)
from lms.job.doctype.lms_job_application import lms_job_application
from lms.job.doctype.lms_job_application.lms_job_application import apply, email_applicant, get_applications
from lms.lms.page_meta import get_meta_from_document
from lms.tests.test_helpers import BaseTestUtils

CLOSED_SPELLINGS = (
	None,
	"Closed",
	["=", "Closed"],
	["in", ["Closed"]],
	["in", ["Open", "Closed"]],
	["!=", "Open"],
	["not in", ["Open"]],
	["like", "Clo%"],
	["is", "set"],
)


def blank_pdf() -> bytes:
	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	stream = BytesIO()
	writer.write(stream)
	return stream.getvalue()


BLANK_PDF = blank_pdf()


class TestJobVisibility(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.hash = hash
		cls.poster = cls._create_user(f"job-poster-{hash}@example.com", "Job", "Poster", ["LMS Student"])
		cls.student = cls._create_user(f"job-stud-{hash}@example.com", "Job", "Stud", ["LMS Student"])
		cls.moderator = cls._create_user(f"job-mod-{hash}@example.com", "Job", "Mod", ["Moderator"])

		cls.open_job = cls._post_job("Open")
		cls.closed_job = cls._post_job("Closed")

	@classmethod
	def _post_job(cls, status):
		return frappe.get_doc("Job Opportunity", cls._post_job_as(cls.poster.name, status))

	@classmethod
	def _post_job_as(cls, user, status, **fields):
		frappe.set_user(user)
		try:
			name = save_job_opportunity(
				"new",
				{
					"job_title": f"{status} job {cls.hash}",
					"status": status,
					"location": "Remote",
					"type": "Full Time",
					"description": "A job.",
					"company_name": f"Company {cls.hash}",
					"company_website": "https://example.com",
					"company_email_address": cls.poster.name,
					"company_logo": "https://example.com/logo.png",
					"country": frappe.db.get_value("Country", {}, "name"),
					**fields,
				},
			)
		finally:
			frappe.set_user("Administrator")
		return name

	def _set_guest_access(self, value):
		"""`guest_access_allowed` reads through `frappe.get_cached_value`, so clear the cache after the write."""
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")

	def as_user(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def listed(self, user, status):
		filters = {"status": status} if status is not None else {}
		jobs = self.as_user(user, get_job_opportunities, filters=frappe._dict(filters), page_length=1000)
		return {job.name for job in jobs}

	def test_closed_posts_are_not_listed_to_guest_or_another_user(self):
		for user in ("Guest", self.student.name):
			for status in CLOSED_SPELLINGS:
				with self.subTest(user=user, status=status):
					self.assertNotIn(self.closed_job.name, self.listed(user, status))

	def test_closed_posts_are_not_counted_for_guest_or_another_user(self):
		for user in ("Guest", self.student.name):
			for status in CLOSED_SPELLINGS:
				with self.subTest(user=user, status=status):
					filters = {"status": status} if status is not None else {}
					everyone = self.as_user(self.moderator.name, get_job_opportunities_count, filters)
					theirs = self.as_user(user, get_job_opportunities_count, filters)
					listed = len(
						self.as_user(user, get_job_opportunities, filters=filters, page_length=100000)
					)
					self.assertEqual(theirs, listed)
					self.assertLess(theirs, everyone)

	def test_or_filters_do_not_reach_a_closed_post(self):
		or_spellings = ({"status": "Closed"}, {"job_title": ["like", f"%{self.hash}%"]})
		for user in ("Guest", self.student.name):
			for or_filters in or_spellings:
				with self.subTest(user=user, or_filters=or_filters):
					jobs = self.as_user(
						user, get_job_opportunities, or_filters=frappe._dict(or_filters), page_length=1000
					)
					self.assertNotIn(self.closed_job.name, {job.name for job in jobs})

	def test_the_count_applies_the_or_filters(self):
		or_filters = frappe._dict(job_title=f"Open job {self.hash}", location="Nowhere")
		count = self.as_user(self.moderator.name, get_job_opportunities_count, or_filters=or_filters)
		self.assertEqual(count, 1)

	def test_a_closed_post_has_no_details_for_guest_or_another_user(self):
		for user in ("Guest", self.student.name):
			with self.subTest(user=user):
				self.assertFalse(self.as_user(user, get_job_details, self.closed_job.name))
				meta = self.as_user(user, get_meta_from_document, f"job-openings/{self.closed_job.name}")
				self.assertNotIn(self.closed_job.job_title, str(meta))

	def test_a_closed_post_keeps_its_details_for_the_poster_and_a_moderator(self):
		for user in (self.poster.name, self.moderator.name):
			with self.subTest(user=user):
				details = self.as_user(user, get_job_details, self.closed_job.name)
				self.assertEqual(details.job_title, self.closed_job.job_title)
				meta = self.as_user(user, get_meta_from_document, f"job-openings/{self.closed_job.name}")
				self.assertEqual(meta.get("title"), self.closed_job.job_title)

	def test_guests_see_no_jobs_when_guest_access_is_off(self):
		previous = frappe.db.get_single_value("LMS Settings", "allow_guest_access")
		self._set_guest_access(0)
		self.addCleanup(self._set_guest_access, previous)

		self.assertEqual(self.listed("Guest", "Open"), set())
		count = self.as_user("Guest", get_job_opportunities_count, filters=frappe._dict(status="Open"))
		self.assertEqual(count, 0)
		self.assertIsNone(self.as_user("Guest", get_job_details, self.open_job.name))
		meta = self.as_user("Guest", get_meta_from_document, f"job-openings/{self.open_job.name}")
		self.assertNotEqual((meta or {}).get("title"), self.open_job.job_title)

		self.assertIn(self.open_job.name, self.listed(self.student.name, "Open"))
		details = self.as_user(self.student.name, get_job_details, self.open_job.name)
		self.assertEqual(details.job_title, self.open_job.job_title)

	def test_only_the_poster_or_a_moderator_edits_a_post(self):
		"""Learners hold no DocPerm on Job Opportunity; LMS's job form answers by `posted_job`."""
		for user, allowed in (
			(self.poster.name, True),
			(self.moderator.name, True),
			(self.student.name, False),
		):
			with self.subTest(user=user):
				if allowed:
					form = self.as_user(user, get_job_form, self.open_job.name)
					self.assertEqual(form.job_title, self.open_job.job_title)
					self.as_user(user, save_job_opportunity, self.open_job.name, {"location": user})
					self.assertEqual(
						frappe.db.get_value("Job Opportunity", self.open_job.name, "location"), user
					)
					continue
				with self.assertRaises(frappe.PermissionError):
					self.as_user(user, get_job_form, self.open_job.name)
				with self.assertRaises(frappe.PermissionError):
					self.as_user(user, save_job_opportunity, self.open_job.name, {"location": "Taken"})

	def test_job_posting_switched_off_refuses_a_learner(self):
		"""E-5: allow_job_posting only hid the New button."""
		frappe.db.set_single_value("LMS Settings", "allow_job_posting", 0)
		with self.assertRaises(frappe.PermissionError):
			self._post_job_as(self.student.name, "Open")
		for job in (self.open_job.name, self.closed_job.name):
			with self.subTest(job=job), self.assertRaises(frappe.PermissionError):
				self.as_user(
					self.poster.name, save_job_opportunity, job, {"status": "Open", "job_title": "New ad"}
				)
		self.as_user(self.poster.name, save_job_opportunity, self.open_job.name, {"status": "Closed"})
		self.assertEqual(frappe.db.get_value("Job Opportunity", self.open_job.name, "status"), "Closed")

	def test_the_list_always_has_a_page_size(self):
		self.assertEqual(len(get_job_opportunities(page_length=0)), 1)

	def test_the_hourly_limit_counts_saved_posts_only(self):
		counter = f"rl:{job_opportunity.__name__}.count_job_post"
		for user in (self.poster.name, self.moderator.name):
			key = frappe.cache.make_key(f"{counter}:{user}:3600")
			self.addCleanup(frappe.cache.delete, key)
			frappe.cache.incrby(key, 2)
		with patch.object(frappe.local, "request", MagicMock(), create=True):
			for _attempt in range(3):
				with self.assertRaises(frappe.ValidationError):
					self._post_job_as(self.poster.name, "Open", company_website="not a website")
			self.assertTrue(self._post_job_as(self.poster.name, "Open"))
			with self.assertRaises(frappe.RateLimitExceededError):
				self._post_job_as(self.poster.name, "Open")
			self.as_user(self.poster.name, save_job_opportunity, self.open_job.name, {"status": "Closed"})
			for _post in range(2):
				self.assertTrue(self._post_job_as(self.moderator.name, "Open"))

	def test_a_post_inserted_past_docperms_keeps_to_the_same_role_and_limit(self):
		"""The job-opportunity web form inserts this way."""
		values = {**self.open_job.as_dict(), "name": None}

		def insert():
			# nosemgrep: lms-unjustified-ignore-permissions - as Frappe's web form inserts
			frappe.get_doc(dict(values)).insert(ignore_permissions=True)

		visitor = self._user("Job Visitor")
		frappe.get_doc("User", visitor).remove_roles("LMS Student")
		frappe.clear_cache(user=visitor)
		with self.assertRaises(frappe.PermissionError):
			self.as_user(visitor, insert)
		with patch.object(job_opportunity, "count_job_post") as count:
			self.as_user(self.moderator.name, insert)
			count.assert_not_called()
			self.as_user(self.poster.name, insert)
			count.assert_called_once()

	def test_the_web_form_asks_for_every_mandatory_field(self):
		asked = set(
			frappe.get_all("Web Form Field", {"parent": "job-opportunity", "reqd": 1}, pluck="fieldname")
		)
		mandatory = {field.fieldname for field in frappe.get_meta("Job Opportunity").fields if field.reqd}
		self.assertLessEqual(mandatory, asked)

	def test_a_description_is_sanitised_even_when_it_parses_as_json(self):
		"""E-8."""
		job = self._post_job_as(self.poster.name, "Open", description='"<img src=x onerror=alert(1)>"')
		self.assertNotIn("onerror", frappe.db.get_value("Job Opportunity", job, "description"))

	def test_an_expired_post_closes_and_leaves_search(self):
		"""E-15: the daily close skipped the search index update."""
		frappe.db.set_value("Job Opportunity", self.open_job.name, "creation", "2020-01-01")
		with patch.object(job_opportunity, "update_doc_index") as update_doc_index:
			job_opportunity.update_job_openings()
		self.assertEqual(frappe.db.get_value("Job Opportunity", self.open_job.name, "status"), "Closed")
		self.assertIn(self.open_job.name, {call.args[0].name for call in update_doc_index.call_args_list})


class TestJobApplications(BaseTestUtils):
	"""E-1, E-25: an applicant's resume and email reach the post's poster and nobody else."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.poster = cls._user("Poster")
		cls.applicant = cls._user("Applicant")
		cls.outsider = cls._user("Outsider")
		frappe.set_user(cls.poster)
		cls.job = save_job_opportunity(
			"new",
			{
				"job_title": f"Hiring {frappe.generate_hash(length=6)}",
				"status": "Open",
				"location": "Remote",
				"type": "Full Time",
				"description": "A job.",
				"company_name": "Acme",
				"company_website": "https://example.com",
				"company_email_address": "jobs@example.com",
				"company_logo": "https://example.com/logo.png",
				"country": frappe.db.get_value("Country", {}, "name"),
			},
		)
		frappe.set_user("Administrator")

	def resume(self, owner, extension="pdf"):
		frappe.set_user(owner)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"resume-{frappe.generate_hash(length=6)}.{extension}",
				"content": BLANK_PDF if extension == "pdf" else b"cv",
				"is_private": 1,
			}
		).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		self.addCleanup(lambda: os.path.exists(file.get_full_path()) and os.remove(file.get_full_path()))
		return file.file_url

	def apply_as(self, user, resume):
		frappe.set_user(user)
		with patch("frappe.sendmail"):
			return apply(self.job, resume)

	def test_posting_without_an_lms_role_says_why(self):
		frappe.get_doc("User", self.outsider).remove_roles("LMS Student")
		frappe.clear_cache(user=self.outsider)
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError) as raised:
			save_job_opportunity("new", {"job_title": "Nope"})
		self.assertTrue(str(raised.exception) or frappe.local.message_log)

	def test_a_resume_must_be_the_applicants_own_file(self):
		with self.assertRaises(frappe.PermissionError):
			self.apply_as(self.applicant, self.resume(self.outsider))
		with self.assertRaises(frappe.ValidationError):
			self.apply_as(self.applicant, "/files/does-not-exist.pdf")
		application = self.apply_as(self.applicant, self.resume(self.applicant))
		self.assertEqual(frappe.db.get_value("LMS Job Application", application, "user"), self.applicant)

	def test_the_hourly_limit_counts_saved_applications_only(self):
		key = f"rl:{lms_job_application.__name__}.count_job_application:{self.applicant}:3600"
		key = frappe.cache.make_key(key)
		self.addCleanup(frappe.cache.delete, key)
		frappe.cache.incrby(key, 30)
		refused, accepted = self.resume(self.applicant, "txt"), self.resume(self.applicant)
		with patch.object(frappe.local, "request", MagicMock(), create=True):
			with self.assertRaisesRegex(frappe.ValidationError, "PDF"):
				self.apply_as(self.applicant, refused)
			with self.assertRaises(frappe.RateLimitExceededError):
				self.apply_as(self.applicant, accepted)

	def test_a_resume_must_be_a_pdf(self):
		with self.assertRaisesRegex(frappe.ValidationError, "PDF"):
			self.apply_as(self.applicant, self.resume(self.applicant, "txt"))

	def test_a_closed_job_takes_no_application(self):
		frappe.db.set_value("Job Opportunity", self.job, "status", "Closed")
		with self.assertRaisesRegex(frappe.ValidationError, "job is closed"):
			self.apply_as(self.applicant, self.resume(self.applicant))

	def test_only_the_poster_reads_and_mails_applicants_by_application_never_by_email(self):
		application = self.apply_as(self.applicant, self.resume(self.applicant))
		for user in (self.applicant, self.outsider):
			frappe.set_user(user)
			with self.subTest(user=user), patch("frappe.core.doctype.communication.email._make") as make:
				with self.assertRaises(frappe.PermissionError):
					email_applicant(application, "Hi", "Body")
				make.assert_not_called()
		frappe.set_user(self.poster)
		rows = get_applications(self.job)["applications"]
		self.assertEqual([row["name"] for row in rows], [application])
		self.assertEqual(len(get_applications(self.job, page_length=0)["applications"]), 1)
		self.assertFalse({"user", "email"} & set(rows[0]))
		account = "frappe.core.doctype.communication.communication.Communication.get_outgoing_email_account"
		with patch(account), patch("frappe.sendmail"):
			sent = email_applicant(application, "Hi", "Body")
		self.assertEqual(
			frappe.db.get_value("Communication", sent, "recipients"),
			frappe.db.get_value("User", self.applicant, "email"),
		)
		self.assertFalse(any(frappe.db.get_value("Communication", sent, ["cc", "bcc"])))
