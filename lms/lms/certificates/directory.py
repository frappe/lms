"""The public list of certified members."""

from typing import TypedDict

import frappe
from frappe import _
from frappe.query_builder import functions as fn
from frappe.utils import cint, cstr
from pypika.queries import QueryBuilder

from lms.lms.learner_methods import allow_learners
from lms.lms.roles import Member

MAX_PARTICIPANTS_PAGE = 100
MAX_START = 10000


class CertifiedParticipant(TypedDict):
	full_name: str
	user_image: str | None
	username: str
	headline: str | None
	open_to: str | None
	issue_date: str
	certificate_count: int


class CertificationCategory(TypedDict):
	label: str
	value: str


# POST too: frappe-ui list resources and call() post.
@allow_learners
@frappe.whitelist(methods=["POST"])
@frappe.read_only()
def get_certified_participants(
	filters: dict | None = None, start: int = 0, limit_page_length: int = 40
) -> list[CertifiedParticipant]:
	"""Holders of published certificates, latest first, at most 100 a page. For anyone with an LMS role."""
	page_length = min(max(cint(limit_page_length), 1), MAX_PARTICIPANTS_PAGE)
	Certificate = frappe.qb.DocType("LMS Certificate")
	User = frappe.qb.DocType("User")
	# One page of members is counted first, so only its rows read the wide User columns.
	page = (
		get_certification_query(filters)
		.select(
			Certificate.member,
			User.username,
			fn.Max(Certificate.issue_date).as_("issue_date"),
			fn.Count(Certificate.name).as_("certificate_count"),
		)
		.groupby(Certificate.member, User.username)
		# Many members share an issue date; the username tie-break keeps each page the same on every load.
		.orderby(fn.Max(Certificate.issue_date), order=frappe.qb.desc)
		.orderby(User.username)
		.offset(min(max(cint(start), 0), MAX_START))
		.limit(page_length)
	).as_("page")
	query = (
		frappe.qb.from_(page)
		.join(User)
		.on(User.name == page.member)
		.select(
			page.issue_date,
			User.full_name,
			User.user_image,
			User.username,
			User.headline,
			User.open_to,
			page.certificate_count,
		)
		.orderby(page.issue_date, order=frappe.qb.desc)
		.orderby(page.username)
	)
	return query.run(as_dict=True)


# POST too: frappe-ui list resources and call() post.
@allow_learners
@frappe.whitelist(methods=["POST"])
@frappe.read_only()
def get_count_of_certified_members(filters: dict | None = None) -> int:
	"""How many people hold a published certificate matching `filters`. For anyone with an LMS role."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	query = get_certification_query(filters).select(fn.Count(Certificate.member).distinct())
	return query.run()[0][0]


def get_certification_query(filters: dict | None = None) -> QueryBuilder:
	"""Published certificates of enabled users matching `filters`, by the titles of published courses
	and batches only. A holder stays listed once the course is unpublished: the certificate is
	theirs and the page shows no title, but `category` no longer finds it."""
	if not Member().has_lms_role:
		frappe.throw(_("You do not have permission to access certificates."), frappe.PermissionError)
	Certificate = frappe.qb.DocType("LMS Certificate")
	User = frappe.qb.DocType("User")
	Course = frappe.qb.DocType("LMS Course")
	Batch = frappe.qb.DocType("LMS Batch")
	query = (
		frappe.qb.from_(Certificate)
		.join(User)
		.on(Certificate.member == User.name)
		.left_join(Course)
		.on((Certificate.course == Course.name) & (Course.published == 1))
		.left_join(Batch)
		.on((Certificate.batch_name == Batch.name) & (Batch.published == 1))
		.where(Certificate.published == 1)
		.where(User.enabled == 1)
	)
	filters = filters or {}
	if not isinstance(filters, dict):
		frappe.throw(_("Filters must be an object."))
	if filters.get("category"):
		pattern = f"%{cstr(filters['category'])}%"
		query = query.where(Course.title.like(pattern) | Batch.title.like(pattern))
	if filters.get("member_name"):
		value = filters["member_name"]
		# The SPA sends ["like", "%text%"]; anything else is matched as a substring.
		is_like = isinstance(value, list | tuple) and len(value) > 1 and isinstance(value[1], str)
		query = query.where(User.full_name.like(value[1] if is_like else f"%{cstr(value)}%"))
	if filters.get("open_to_work"):
		query = query.where(User.open_to == "Work")
	if filters.get("hiring"):
		query = query.where(User.open_to == "Hiring")
	return query


# POST too: frappe-ui list resources post.
@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_certification_categories() -> list[CertificationCategory]:
	"""The live titles of the published courses and batches that published certificates are for.
	Any signed-in user may call."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	Course = frappe.qb.DocType("LMS Course")
	Batch = frappe.qb.DocType("LMS Batch")
	titles = (
		frappe.qb.from_(Certificate)
		.left_join(Course)
		.on((Certificate.course == Course.name) & (Course.published == 1))
		.left_join(Batch)
		.on((Certificate.batch_name == Batch.name) & (Batch.published == 1))
		.select(fn.Coalesce(Course.title, Batch.title))
		.distinct()
		.where(Certificate.published == 1)
	).run(pluck=True)
	return [{"label": title, "value": title} for title in sorted(title for title in titles if title)]
