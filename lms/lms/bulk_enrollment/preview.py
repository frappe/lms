"""What enrolling these people would do, before it is done."""

import frappe
from frappe import _
from frappe.utils import cint, flt
from pypika.queries import QueryBuilder
from pypika.terms import ExistsCriterion

from lms.lms.access.site import limit_to_visible_users
from lms.lms.bulk_enrollment.enroll import (
	ENROLL_TARGETS,
	RESERVED_USERS,
	can_enroll_others,
	get_paid_kind,
	is_hidden_email,
	require_enroll_target,
)
from lms.lms.bulk_enrollment.parsing import parse_members
from lms.lms.roles import LMS_ROLES, Member, holds_only
from lms.lms.student_view import batch_learners

MAX_SEARCH_RESULTS: int = 20


def get_preview(doctype: str, docname: str, members: list[str], purchased_certificate: bool) -> dict:
	if not members:
		return {"rows": [], **get_target_summary(doctype, docname)}

	enrollment_doctype, link_field = ENROLL_TARGETS[doctype]
	is_course = doctype == "LMS Course"
	users = get_users_by_member(members)

	Enrollment = frappe.qb.DocType(enrollment_doctype)
	enrollment_fields = [Enrollment.member] + ([Enrollment.purchased_certificate] if is_course else [])
	enrolled = {
		row.member: row
		for row in frappe.qb.from_(Enrollment)
		.select(*enrollment_fields)
		.where(Enrollment[link_field] == docname)
		.where(Enrollment.member.isin([user.name for user in users.values()] or [""]))
		.run(as_dict=True)
	}

	upgrading = is_course and purchased_certificate
	rows = []
	for member in members:
		user = users.get(member.lower())
		rows.append(
			{
				"member": member,
				"full_name": user.full_name if user else None,
				"user_image": user.user_image if user else None,
				"status": "ready"
				if is_hidden_email(member)
				else _preview_status(user, user and enrolled.get(user.name), upgrading),
				"linkable_payments": [],
			}
		)

	attach_linkable_payments(doctype, docname, purchased_certificate, rows, users)
	return {"rows": rows, **get_target_summary(doctype, docname)}


def get_users_by_member(members: list[str]) -> dict[str, frappe._dict]:
	"""The users `members` name (see get_member_fields), by lowercased member, in one query.
	A non-Moderator's emails are not looked up."""
	moderator = Member().is_moderator
	usernames = [member for member in members if "@" not in member]
	emails = [member for member in members if "@" in member] if moderator else []
	User = frappe.qb.DocType("User")
	condition = User.username.isin(usernames or [""]) | User.email.isin(emails or [""])
	if moderator:
		condition |= User.name.isin(members)
	rows = (
		frappe.qb.from_(User)
		.select(User.name, User.username, User.email, User.enabled, User.full_name, User.user_image)
		.where(condition)
		.run(as_dict=True)
	)
	keys = ("username", "email", "name") if moderator else ("username",)
	return {row[key].lower(): row for row in rows for key in keys if row[key]}


def _preview_status(user: frappe._dict | None, enrollment: frappe._dict | None, upgrading: bool) -> str:
	if not user:
		return "no_user"
	if not user.enabled:
		return "disabled"
	if not enrollment:
		return "ready"
	if upgrading:
		return "certificate_purchased" if enrollment.purchased_certificate else "upgrade"
	return "enrolled"


def attach_linkable_payments(
	doctype: str, docname: str, purchased_certificate: bool, rows: list[dict], users: dict
) -> None:
	kind = get_paid_kind(doctype, docname, purchased_certificate)
	if not kind or not can_enroll_others(doctype, docname):
		return
	candidates = [r for r in rows if r["status"] in ("ready", "upgrade") and r["member"].lower() in users]
	if not candidates:
		return

	enrollment_doctype, link_field = ENROLL_TARGETS[doctype]
	Payment = frappe.qb.DocType("LMS Payment")
	Enrollment = frappe.qb.DocType(enrollment_doctype)
	used = (
		frappe.qb.from_(Enrollment)
		.select(Enrollment.payment)
		.where(Enrollment[link_field] == docname)
		.where(Enrollment.payment != "")
	)
	payments = (
		frappe.qb.from_(Payment)
		.select(Payment.name, Payment.member, Payment.amount, Payment.currency, Payment.creation)
		.where(Payment.member.isin([users[r["member"].lower()].name for r in candidates]))
		.where(Payment.payment_for_document_type == doctype)
		.where(Payment.payment_for_document == docname)
		.where(Payment.payment_for_certificate == int(kind == "certificate"))
		.where(Payment.payment_received == 1)
		.where(Payment.name.notin(used))
		.orderby(Payment.creation, order=frappe.qb.desc)
		.run(as_dict=True)
	)
	by_member: dict[str, list[dict]] = {}
	for payment in payments:
		by_member.setdefault(payment.member, []).append(
			{key: payment[key] for key in ("name", "amount", "currency", "creation")}
		)
	for row in candidates:
		row["linkable_payments"] = by_member.get(users[row["member"].lower()].name, [])


def get_target_summary(doctype: str, docname: str) -> dict:
	if doctype == "LMS Course":
		price, currency = frappe.db.get_value("LMS Course", docname, ["course_price", "currency"])
		return {"seats_left": None, "amount": flt(price), "currency": currency}

	amount, currency, seat_count = frappe.db.get_value(
		"LMS Batch", docname, ["amount", "currency", "seat_count"]
	)
	seats_left = None
	if seat_count:
		seats_left = cint(seat_count) - frappe.db.count("LMS Batch Enrollment", batch_learners(docname))
	return {"seats_left": seats_left, "amount": flt(amount), "currency": currency}


def search_users(
	doctype: str, docname: str, txt: str, include_enrolled: bool, page_length: int, names: list[str] | None
) -> list[dict]:
	"""Enrollable users by username, matched on the full name or username, or exactly the
	usernames in `names`. Moderators also match emails in `names`, and get each user's email
	to map a pasted email to its user."""
	if names is not None and not names:
		return []

	moderator = Member().is_moderator
	User = frappe.qb.DocType("User")
	query = (
		frappe.qb.from_(User)
		.select(User.username, User.email, User.full_name, User.user_image)
		.where(User.enabled == 1)
		.where(User.username.isnotnull())
		.where(User.name.notin(RESERVED_USERS))
	)
	if not moderator:
		query = query.where(holds_only(User.name, LMS_ROLES))
	query = limit_to_visible_users(query)
	query = query.where(~ExistsCriterion(_blocking_enrollment(doctype, docname, include_enrolled)))
	if names is not None:
		match = User.username.isin(names)
		query = query.where(match | User.email.isin(names) if moderator else match).orderby(User.username)
	else:
		if txt:
			query = query.where(User.full_name.like(f"%{txt}%") | User.username.like(f"%{txt}%"))
		query = (
			query.orderby(User.full_name).orderby(User.username).limit(min(page_length, MAX_SEARCH_RESULTS))
		)
	return [
		{
			"value": user.username,
			"label": user.full_name or user.username,
			"description": user.username,
			"image": user.user_image,
			**({"email": user.email} if moderator else {}),
		}
		for user in query.run(as_dict=True)
	]


def _blocking_enrollment(doctype: str, docname: str, include_enrolled: bool) -> QueryBuilder:
	enrollment_doctype, link_field = ENROLL_TARGETS[doctype]
	Enrollment = frappe.qb.DocType(enrollment_doctype)
	User = frappe.qb.DocType("User")
	blocking = (
		frappe.qb.from_(Enrollment)
		.select(1)
		.where(Enrollment[link_field] == docname)
		.where(Enrollment.member == User.name)
	)
	if include_enrolled and doctype == "LMS Course":
		blocking = blocking.where(Enrollment.purchased_certificate == 1)
	return blocking


@frappe.whitelist(methods=["POST"])
def get_bulk_enrollment_preview(
	doctype: str, docname: str, members: list | str, purchased_certificate: bool = False
) -> dict:
	"""What bulk-enrolling these members would do: a status per member, the seats left and the price."""
	if not isinstance(doctype, str) or not isinstance(docname, str):
		frappe.throw(_("Invalid course or batch."))
	require_enroll_target(doctype, docname)
	if not isinstance(members, list | str):
		frappe.throw(_("Members must be a list of users."))
	if not isinstance(purchased_certificate, bool | int) or purchased_certificate not in (0, 1):
		frappe.throw(_("Purchased certificate must be true or false."))
	return get_preview(doctype, docname, parse_members(members), bool(purchased_certificate))


@frappe.whitelist(methods=["POST"])
def search_users_to_enroll(
	enroll_doctype: str,
	enroll_docname: str,
	txt: str = "",
	include_enrolled: bool = False,
	page_length: int = 10,
	names: list | str | None = None,
) -> list[dict]:
	"""Enabled users matching `txt` who can be enrolled, or exactly the usernames in `names`
	to label chips, each named by username."""
	if not isinstance(enroll_doctype, str) or not isinstance(enroll_docname, str):
		frappe.throw(_("Invalid course or batch."))
	require_enroll_target(enroll_doctype, enroll_docname)
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))
	if not isinstance(include_enrolled, bool | int) or include_enrolled not in (0, 1):
		frappe.throw(_("Include enrolled must be true or false."))
	if isinstance(page_length, bool) or not isinstance(page_length, int | str):
		frappe.throw(_("Page length must be a number."))
	if not isinstance(names, list | str | None):
		frappe.throw(_("Names must be a list of users."))
	return search_users(
		enroll_doctype,
		enroll_docname,
		txt.strip(),
		bool(include_enrolled),
		max(cint(page_length), 1),
		parse_members(names) if names is not None else None,
	)
