# Copyright (c) 2024, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Count
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, get_email_address

from lms.job.doctype.job_opportunity.job_opportunity import posted_job
from lms.lms.access.course import validate_filed_for_self
from lms.lms.files import get_attachable_file, read_file_bytes, validate_attachable_file
from lms.lms.learner_methods import allow_learners
from lms.lms.locking import locked_count

MAX_APPLICATIONS_PAGE = 100


# Each application emails the job's poster.
@rate_limit(limit=30, seconds=60 * 60, user_based=True)
def count_job_application() -> None:
	"""Refuse a user's 31st application in an hour."""


class LMSJobApplication(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Data | None
		job: DF.Link
		job_title: DF.Data | None
		resume: DF.Attach
		user: DF.Link
	# end: auto-generated types

	def validate(self) -> None:
		validate_filed_for_self(self, "user")
		self.validate_job_open()
		self.validate_duplicate()
		validate_attachable_file(self, "resume")
		self.validate_resume_exists()

	def validate_job_open(self) -> None:
		if self.is_new() and frappe.db.get_value("Job Opportunity", self.job, "status") == "Closed":
			frappe.throw(_("This job is closed, so it no longer takes applications."))

	def after_insert(self) -> None:
		self.validate_against_committed_rows()
		if self.user == frappe.session.user:
			count_job_application()
		outgoing_email_account = frappe.get_cached_value(
			"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name"
		)
		if outgoing_email_account or frappe.conf.get("mail_login"):
			try:
				self.send_email_to_employer()
			except Exception:
				# The application stands even when its email cannot be made.
				self.log_error(_("Could not email the employer about a job application"))

	def on_update(self) -> None:
		# An edit that moves an application to another job or user races new
		# applications to it the same way an insert does.
		if not self.flags.in_insert and (self.has_value_changed("job") or self.has_value_changed("user")):
			self.validate_against_committed_rows()

	def validate_duplicate(self) -> None:
		"""Applications to one job queue on its row. A locking read here, before this
		row exists, would take a gap lock that a first application to another job can
		deadlock with, so the read that sees committed rows runs after the insert."""
		frappe.db.get_value("Job Opportunity", self.job, "name", for_update=True)
		if frappe.db.exists(
			"LMS Job Application", {"job": self.job, "user": self.user, "name": ["!=", self.name]}
		):
			self.throw_duplicate()

	def validate_against_committed_rows(self) -> None:
		"""validate() reads this request's snapshot, which misses an application
		committed while it waited on the job lock."""
		if locked_count("LMS Job Application", {"job": self.job, "user": self.user}) > 1:
			self.throw_duplicate()

	def throw_duplicate(self) -> None:
		frappe.throw(_("You have already applied for this job."))

	def validate_resume_exists(self) -> None:
		if self.resume and not self.resume.lower().endswith(".pdf"):
			frappe.throw(_("Only PDF file is allowed."))
		if self.resume and not get_attachable_file(self.resume, self, frappe.session.user):
			frappe.throw(_("Please upload the resume again. The uploaded file could not be found."))

	def send_email_to_employer(self) -> None:
		"""Mail the resume to the poster's own account, never to an address typed on the post."""
		poster = frappe.db.get_value("Job Opportunity", self.job, "owner")
		resume = get_attachable_file(self.resume, self, frappe.session.user)
		if not poster or not resume:
			return
		subject = _("New Job Applicant")
		resume_file = frappe.get_doc("File", resume.name)
		frappe.sendmail(
			recipients=get_email_address(poster),
			subject=subject,
			template="job_application",
			args={
				"full_name": frappe.db.get_value("User", self.user, "full_name"),
				"job_title": self.job_title,
			},
			attachments=[{"fname": resume_file.file_name, "fcontent": read_file_bytes(resume_file)}],
			header=[subject, "green"],
			retry=3,
		)


# email-ids: applicants and posters may use REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["POST"])
def apply(job: str, resume: str) -> str:
	"""Apply to `job` as the caller. validate checks duplicates and the resume file."""
	doc = frappe.get_doc(
		{"doctype": "LMS Job Application", "job": job, "user": frappe.session.user, "resume": resume}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own application; validate checks it
	doc.insert(ignore_permissions=True)
	return doc.name


@allow_learners
@frappe.whitelist(methods=["GET"])
def has_applied(job: str) -> bool:
	"""Whether the caller applied to `job`."""
	return bool(frappe.db.exists("LMS Job Application", {"job": job, "user": frappe.session.user}))


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_applications(job: str, search: str | None = None, page_length: int = 24) -> dict:
	"""The first `page_length` applications to a job the caller posted, newest first,
	applicants by name, and the total. `search` matches the applicant's name or username."""
	check_posted_job(job)
	page_length = min(max(cint(page_length), 1), MAX_APPLICATIONS_PAGE)
	application = frappe.qb.DocType("LMS Job Application")
	user = frappe.qb.DocType("User")
	query = (
		frappe.qb.from_(application)
		.join(user)
		.on(user.name == application.user)
		.where(application.job == job)
	)
	if search:
		query = query.where(user.full_name.like(f"%{search}%") | user.username.like(f"%{search}%"))

	rows = (
		query.select(
			application.name,
			application.creation,
			application.resume,
			application.job_title,
			user.username,
			user.full_name,
			user.user_image,
		)
		.orderby(application.creation, order=frappe.qb.desc)
		.limit(page_length)
		.run(as_dict=True)
	)
	total = query.select(Count("*")).run()[0][0]
	return {"applications": rows, "total": total}


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
def email_applicant(application: str, subject: str, message: str) -> str:
	"""Email an applicant as the job's poster or a Moderator. The address is looked up here,
	so the caller never holds it, and the mail goes to nobody else."""
	from frappe.core.doctype.communication.email import _make

	for value in (application, subject, message):
		if not isinstance(value, str):
			frappe.throw(_("Application, subject and message must be strings."))
	user, job = frappe.db.get_value("LMS Job Application", application, ["user", "job"]) or (None, None)
	if not user or not posted_job(job):
		frappe.throw(_("Only the job's poster can email an applicant."), frappe.PermissionError)
	return _make(
		doctype="LMS Job Application",
		name=application,
		recipients=get_email_address(user),
		subject=subject,
		content=message,
		send_email=1,
		now=True,
	)["name"]


@allow_learners
@frappe.whitelist(methods=["GET"])
def download_resume(application: str) -> None:
	"""Send the job's poster an applicant's resume, a file only the applicant may read."""
	doc = frappe.get_doc("LMS Job Application", application)
	check_posted_job(doc.job)
	resume = get_attachable_file(doc.resume, doc, doc.user)
	if not resume:
		frappe.throw(_("The resume could not be found."), frappe.DoesNotExistError)
	resume_file = frappe.get_doc("File", resume.name)
	frappe.local.response.update(
		{"type": "download", "filename": resume_file.file_name, "filecontent": read_file_bytes(resume_file)}
	)


def check_posted_job(job: str) -> None:
	if not posted_job(job):
		frappe.throw(_("Only the job's poster can read its applications."), frappe.PermissionError)
