"""What the course and batch student lists share: the user and payment joins, filters and row fields."""

import frappe
from frappe.utils import flt
from pypika import functions as fn
from pypika.queries import QueryBuilder, Table
from pypika.terms import Criterion

from lms.lms.dashboard.common import payment_status, student_email, student_search


def students_query(
	query: QueryBuilder,
	facts: frappe._dict,
	conditions: dict[str, Criterion],
	stage: str | None,
	search: str | None,
	fields: tuple,
) -> tuple[QueryBuilder, tuple, Table]:
	"""A scope's enrollments with its facts, joined to users and payments, narrowed to the `stage`
	in `conditions` and to the search. Returns the query with no select list, the fields of
	every student plus the scope's own `fields`, and the enrollment table."""
	Enrollment = facts.enrollment
	User = frappe.qb.DocType("User")
	Payment = frappe.qb.DocType("LMS Payment")
	query = (
		query.left_join(User)
		.on(User.name == Enrollment.member)
		.left_join(Payment)
		.on(Payment.name == Enrollment.payment)
	)
	if stage:
		query = query.where(conditions[stage])
	if search:
		query = query.where(student_search(search, User, Enrollment))
	return (
		query,
		(
			Enrollment.name.as_("enrollment"),
			Enrollment.member,
			fn.Coalesce(User.full_name, Enrollment.member_name).as_("member_name"),
			fn.Coalesce(User.user_image, Enrollment.member_image).as_("member_image"),
			User.username,
			student_email(User),
			facts.last_active.as_("last_active"),
			facts.certificate.as_("certificate"),
			Payment.name.as_("payment"),
			Payment.payment_received,
			Payment.amount,
			Payment.currency,
			Enrollment.creation.as_("enrolled_on"),
			*fields,
		),
		Enrollment,
	)


def student_row(row: frappe._dict) -> dict:
	"""The fields of a student row the course and batch lists have in common."""
	has_payment = bool(row.payment)
	return {
		"enrollment": row.enrollment,
		"username": row.username,
		"member_name": row.member_name,
		"member_image": row.member_image,
		"email": row.email,
		"certificate": row.certificate,
		"payment_status": payment_status(row),
		"amount": flt(row.amount) if has_payment else None,
		"currency": row.currency if has_payment else None,
		"last_active": row.last_active,
		"enrolled_on": row.enrolled_on,
	}
