# Copyright (c) 2021, Frappe and contributors
# For license information, please see license.txt

from urllib.parse import quote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import add_months, get_url, getdate, validate_url
from frappe.utils.user import get_system_managers

from lms.lms.permissions import is_site_administrator
from lms.lms.rate_limits import limit_action
from lms.lms.utils import generate_slug, validate_attachable_file, validate_image


class JobOpportunity(Document):
	def before_insert(self):
		# The web form inserts for anyone signed in, so the role is checked here as well.
		frappe.has_permission("Job Opportunity", "create", throw=True)

	def after_insert(self):
		# Once saved, or three mistakes in the form would use up the hour.
		if not moderates_jobs():
			count_job_post()

	def validate(self):
		self.validate_posting_is_on()
		self.validate_urls()
		validate_attachable_file(self, "company_logo")
		self.company_logo = validate_image(self.company_logo)

	def validate_posting_is_on(self):
		"""With posting off, a poster can still close a post, but not publish one or change an open one."""
		if self.status == "Closed" and not self.is_new():
			return
		if not frappe.db.get_single_value("LMS Settings", "allow_job_posting") and not moderates_jobs():
			frappe.throw(_("Job posting is turned off on this site."), frappe.PermissionError)

	def validate_urls(self):
		validate_url(self.company_website, True, ["http", "https"])

	def autoname(self):
		if not self.name:
			self.name = generate_slug(f"{self.job_title}-{self.company_name}", "Job Opportunity")


# Each new post emails every System Manager.
@limit_action(limit=3, seconds=60 * 60, user_based=True)
def count_job_post():
	"""Refuse a user's 4th job post in an hour."""


def moderates_jobs() -> bool:
	return is_site_administrator() or "Moderator" in frappe.get_roles()


def update_job_openings():
	old_jobs = frappe.get_all(
		"Job Opportunity",
		filters={"status": "Open", "creation": ["<=", add_months(getdate(), -3)]},
		pluck="name",
	)

	for job in old_jobs:
		frappe.db.set_value("Job Opportunity", job, "status", "Closed")


@frappe.whitelist(methods=["POST"])
# Unbounded, this endpoint lets any authenticated user flood System Managers'
# inboxes with report emails for the cost of one API call each.
@rate_limit(limit=5, seconds=60 * 60, user_based=True)
def report(job: str, reason: str):
	if not frappe.db.exists("Job Opportunity", job):
		frappe.throw(_("This job post does not exist."), frappe.DoesNotExistError)
	system_managers = get_system_managers(only_name=True)
	user = frappe.db.get_value("User", frappe.session.user, "full_name")
	subject = _("User {0} has reported the job post {1}").format(user, job)
	args = {
		"job": job,
		"job_url": get_url(f"/app/job-opportunity/{quote(job)}", allow_header_override=False),
		"user": user,
		"reason": reason,
	}
	frappe.sendmail(
		recipients=system_managers,
		subject=subject,
		header=[subject, "green"],
		template="job_report",
		args=args,
		now=True,
	)
