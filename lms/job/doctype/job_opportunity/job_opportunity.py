# Copyright (c) 2021, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Count
from frappe.rate_limiter import rate_limit
from frappe.search.sqlite_search import update_doc_index
from frappe.utils import add_months, cint, getdate, strip_html_tags, validate_url

from lms.lms.files import validate_attachable_file, validate_image
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.learner_methods import allow_learners
from lms.lms.list_filters import check_filter_value
from lms.lms.roles import STAFF_ROLES, Member, Role
from lms.lms.users.public import hide_user_emails
from lms.lms.utils import generate_slug, guest_access_allowed, guest_access_required

FORM_FIELDS = (
	"job_title",
	"type",
	"work_mode",
	"location",
	"country",
	"status",
	"description",
	"company_name",
	"company_website",
	"company_email_address",
	"company_logo",
)
LIST_FIELDS = (
	"job_title",
	"location",
	"country",
	"type",
	"work_mode",
	"company_name",
	"company_logo",
	"name",
	"creation",
	"description",
)
FILTER_FIELDS = ("status", "type", "work_mode", "country")
SEARCH_FIELDS = ("job_title", "company_name", "location")
MAX_PAGE_LENGTH = 200


class JobOpportunity(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company_email_address: DF.Data
		company_logo: DF.AttachImage
		company_name: DF.Data
		company_website: DF.Data
		country: DF.Link
		description: DF.TextEditor
		job_title: DF.Data
		location: DF.Data
		status: DF.Literal["Open", "Closed"]
		type: DF.Literal["Full Time", "Part Time", "Freelance", "Contract"]
		work_mode: DF.Literal["", "Remote", "Hybrid", "On-site"]
	# end: auto-generated types

	def before_insert(self) -> None:
		# Here, not in save_job_opportunity: the job-opportunity web form inserts posts too.
		frappe.only_for([*STAFF_ROLES, Role.STUDENT], message=True)

	def after_insert(self) -> None:
		# Once saved, or three mistakes in the form would use up the hour.
		if not Member().is_moderator:
			count_job_post()

	def validate(self) -> None:
		self.validate_posting_is_on()
		# v16's sanitizer passes JSON-shaped HTML through as is.
		self.description = sanitize_rich_text(self.description)
		# An empty one is reported as missing, as the other mandatory fields are.
		if self.company_website:
			validate_url(self.company_website, True, ["http", "https"])
		validate_attachable_file(self, "company_logo")
		self.company_logo = validate_image(self.company_logo)

	def validate_posting_is_on(self) -> None:
		"""With posting off, a poster can still close a post, but not publish one or change an open one."""
		if self.status == "Closed" and not self.is_new():
			return
		if not frappe.db.get_single_value("LMS Settings", "allow_job_posting") and not Member().is_moderator:
			frappe.throw(_("Job posting is turned off on this site."), frappe.PermissionError)

	def autoname(self) -> None:
		if not self.name:
			self.name = generate_slug(f"{self.job_title}-{self.company_name}", "Job Opportunity")

	def close(self) -> None:
		"""Close without validating old rows, and drop the post from search at once."""
		self.db_set("status", "Closed")
		update_doc_index(self)


def update_job_openings() -> None:
	old_jobs = frappe.get_all(
		"Job Opportunity",
		filters={"status": "Open", "creation": ["<=", add_months(getdate(), -3)]},
		pluck="name",
	)
	for job in old_jobs:
		frappe.get_doc("Job Opportunity", job).close()


def posted_job(job: str) -> bool:
	"""Whether the caller posted `job`, or moderates the site."""
	if Member().is_moderator:
		return True
	return bool(job) and frappe.db.get_value("Job Opportunity", job, "owner") == frappe.session.user


def can_see_job(status: str, owner: str) -> bool:
	"""A closed post is for its poster and Moderators; everyone else sees open posts. Guests see
	none when the site turns guest access off."""
	if not guest_access_allowed():
		return False
	return status == "Open" or owner == frappe.session.user or Member().is_moderator


def asks_only_open(status: list | str) -> bool:
	"""Whether a status filter, in any spelling, can match nothing but Open posts.
	Anything else could reach a closed post, so the caller is held to their own."""
	values = status
	if isinstance(status, list | tuple) and len(status) == 2:
		operator, values = status
		if not isinstance(operator, str) or operator.lower() not in ("=", "in"):
			return False
	if not isinstance(values, list | tuple):
		values = [values]
	return list(values) == ["Open"]


def sanitize_job_filters(filters: dict | None, or_filters: dict | None) -> tuple[dict, dict]:
	filters = {f: v for f, v in (filters or {}).items() if f in FILTER_FIELDS}
	or_filters = {f: v for f, v in (or_filters or {}).items() if f in SEARCH_FIELDS}
	for field, value in (filters | or_filters).items():
		check_filter_value(field, value)

	if not Member().is_moderator:
		if "status" not in filters:
			filters["status"] = "Open"
		elif not asks_only_open(filters["status"]):
			filters["owner"] = frappe.session.user
	return filters, or_filters


def count_applicants(jobs: list[str]) -> dict[str, int]:
	if not jobs:
		return {}
	application = frappe.qb.DocType("LMS Job Application")
	query = (
		frappe.qb.from_(application)
		.select(application.job, Count("*"))
		.where(application.job.isin(jobs))
		.groupby(application.job)
	)
	return dict(query.run())


# nosemgrep: security.guest-whitelisted-method - guests see only open posts, and none when guest access is off.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
def get_job_details(job: str) -> dict | None:
	"""A job post, for anyone who may see it: open posts, or closed ones to their poster and Moderators."""
	if not isinstance(job, str):
		frappe.throw(_("Job must be a string."))
	details = frappe.db.get_value(
		"Job Opportunity", job, [*LIST_FIELDS, "company_website", "owner", "status"], as_dict=True
	)
	if not details or not can_see_job(details.status, details.owner):
		return None
	details.applicants = count_applicants([job]).get(job, 0)
	hide_user_emails([details], "owner")
	return details


# nosemgrep: security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_job_opportunities(
	filters: dict | None = None,
	or_filters: dict | None = None,
	start: int = 0,
	page_length: int = 40,
	limit_start: int | None = None,
	limit_page_length: int | None = None,
) -> list[dict]:
	"""Open job posts, newest first; a poster also lists their own closed posts and a Moderator
	every post. `filters` take status, type, work_mode and country; `or_filters` search
	job_title, company_name and location. At most 200 per page."""
	if limit_page_length is not None:
		page_length = limit_page_length
	if limit_start is not None:
		start = limit_start
	filters, or_filters = sanitize_job_filters(filters, or_filters)
	jobs = frappe.get_all(
		"Job Opportunity",
		filters=filters,
		or_filters=or_filters,
		fields=LIST_FIELDS,
		start=max(cint(start), 0),
		page_length=min(max(cint(page_length), 1), MAX_PAGE_LENGTH),
		order_by="creation desc",
	)
	applicants = count_applicants([job.name for job in jobs])
	for job in jobs:
		job.description = strip_html_tags(job.description)
		job.applicants = applicants.get(job.name, 0)
	return jobs


# nosemgrep: security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(int)
def get_job_opportunities_count(filters: dict | None = None, or_filters: dict | None = None) -> int:
	"""How many posts get_job_opportunities lists for the same filters."""
	filters, or_filters = sanitize_job_filters(filters, or_filters)
	rows = frappe.get_all(
		"Job Opportunity", filters=filters, or_filters=or_filters, fields=[{"COUNT": "*", "as": "count"}]
	)
	return rows[0].count


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_job_form(job: str) -> dict:
	"""The editable fields of a job post, for its poster or a Moderator."""
	if not isinstance(job, str) or not posted_job(job):
		frappe.throw(_("Only the job's poster can edit it."), frappe.PermissionError)
	return frappe.db.get_value("Job Opportunity", job, FORM_FIELDS, as_dict=True)


# Each new post emails every System Manager.
@rate_limit(limit=3, seconds=60 * 60, user_based=True)
def count_job_post() -> None:
	"""Refuse a user's 4th job post in an hour."""


# email-ids: learners may post through frappe.client again once they hold DocPerms on Job Opportunity.
@allow_learners
@frappe.whitelist(methods=["POST"])
def save_job_opportunity(job: str, details: dict) -> str:
	"""Post a job (`job` is "new") or update one as its poster or a Moderator. Learners
	hold no DocPerm on Job Opportunity, since REST would hand them `owner`."""
	if not isinstance(job, str) or not isinstance(details, dict):
		frappe.throw(_("Job must be a string and details an object."))
	if job == "new":
		doc = frappe.new_doc("Job Opportunity")
	elif posted_job(job):
		doc = frappe.get_doc("Job Opportunity", job)
	else:
		frappe.throw(_("Only the job's poster can edit it."), frappe.PermissionError)
	doc.update({field: details[field] for field in FORM_FIELDS if field in details})
	# nosemgrep: lms-unjustified-ignore-permissions - before_insert checks who may post, posted_job who may edit; learners hold no DocPerm
	doc.save(ignore_permissions=True)
	return doc.name
