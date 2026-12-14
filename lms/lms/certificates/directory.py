"""The public list of certified members."""

from typing import TypedDict

import frappe
from frappe.query_builder import functions as fn
from frappe.utils import cint, cstr
from pypika.queries import QueryBuilder

MAX_PARTICIPANTS_PAGE = 100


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
@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_certified_participants(
	filters: dict | None = None, start: int = 0, limit_page_length: int = 40
) -> list[CertifiedParticipant]:
	"""Holders of published certificates, latest first, at most 100 a page. Any signed-in user may call."""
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
		.offset(cint(start))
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
@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_count_of_certified_members(filters: dict | None = None) -> int:
	"""How many people hold a published certificate matching `filters`."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	query = get_certification_query(filters).select(fn.Count(Certificate.member).distinct())
	return query.run()[0][0]


def get_certification_query(filters: dict | None = None) -> QueryBuilder:
	"""Published certificates of enabled users matching `filters`, under live course and batch titles."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	User = frappe.qb.DocType("User")
	Course = frappe.qb.DocType("LMS Course")
	Batch = frappe.qb.DocType("LMS Batch")
	query = (
		frappe.qb.from_(Certificate)
		.join(User)
		.on(Certificate.member == User.name)
		.left_join(Course)
		.on(Certificate.course == Course.name)
		.left_join(Batch)
		.on(Certificate.batch_name == Batch.name)
		.where(Certificate.published == 1)
		.where(User.enabled == 1)
	)
	filters = filters or {}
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
@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_certification_categories() -> list[CertificationCategory]:
	"""The live titles of the courses and batches published certificates are for."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	Course = frappe.qb.DocType("LMS Course")
	Batch = frappe.qb.DocType("LMS Batch")
	titles = (
		frappe.qb.from_(Certificate)
		.left_join(Course)
		.on(Certificate.course == Course.name)
		.left_join(Batch)
		.on(Certificate.batch_name == Batch.name)
		.select(fn.Coalesce(Course.title, Batch.title))
		.distinct()
		.where(Certificate.published == 1)
	).run(pluck=True)
	return [{"label": title, "value": title} for title in sorted(title for title in titles if title)]
