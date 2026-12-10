"""The payment recorded for someone staff enroll."""

import frappe
from frappe import _
from frappe.utils import get_email_address

from lms.lms.roles import Member


def resolve_payment(
	user: frappe._dict,
	member: str,
	doctype: str,
	docname: str,
	for_certificate: bool,
	details: frappe._dict | None,
	linked: dict[str, str],
	member_details: dict[str, dict] | None = None,
) -> str | None:
	"""The payment for `user`, whom the caller named `member`."""
	payment = linked.get(member)
	if payment is None:
		payment = next((p for m, p in linked.items() if m.lower() == member.lower()), None)
	if payment is not None:
		validate_linked_payment(payment, user, doctype, docname, for_certificate)
		return payment
	if details is not None:
		override = (member_details or {}).get(member.lower())
		return create_payment(user, doctype, docname, for_certificate, details, override)
	return None


def create_payment(
	user: frappe._dict,
	doctype: str,
	docname: str,
	for_certificate: bool,
	details: frappe._dict,
	override: dict | None = None,
) -> str:
	member = user.name
	# Staff would otherwise record a payment that lets themselves in.
	if member == frappe.session.user and not Member().is_moderator:
		frappe.throw(_("You cannot record a payment for yourself."), frappe.PermissionError)
	override = override or {}
	values = {key: override.get(key, details.get(key)) for key in ("amount", "currency", "source")}
	billing_name = override.get("billing_name", "").strip() or user.full_name or user.username
	address = override["address"] if "address" in override else details.get("address", {})
	if isinstance(address, dict):
		address = create_billing_address(member, billing_name, address) if address else None

	payment = frappe.get_doc(
		{
			"doctype": "LMS Payment",
			"member": member,
			"billing_name": billing_name,
			**values,
			"payment_for_document_type": doctype,
			"payment_for_document": docname,
			"payment_for_certificate": int(for_certificate),
			"payment_received": 1,
			"address": address,
		}
	)
	payment.flags.recorded_by_staff = True
	# nosemgrep: lms-unjustified-ignore-permissions - the endpoint authorised the caller with can_enroll_others; LMS Payment has no DocPerm for instructors
	payment.insert(ignore_permissions=True)
	return payment.name


def create_billing_address(member: str, billing_name: str, address: dict[str, str]) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "Address",
			"address_type": "Billing",
			"address_title": billing_name,
			"email_id": get_email_address(member),
			**address,
			"links": [{"link_doctype": "User", "link_name": member}],
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the endpoint authorised the caller with can_enroll_others; instructors have no Address DocPerm
	doc.insert(ignore_permissions=True)
	return doc.name


def validate_linked_payment(
	payment: str, user: frappe._dict, doctype: str, docname: str, for_certificate: bool
) -> None:
	row = frappe.db.get_value(
		"LMS Payment",
		payment,
		[
			"member",
			"payment_for_document_type",
			"payment_for_document",
			"payment_for_certificate",
			"payment_received",
		],
		as_dict=True,
	)
	matches = (
		row
		and row.member == user.name
		and row.payment_for_document_type == doctype
		and row.payment_for_document == docname
		and bool(row.payment_for_certificate) == bool(for_certificate)
		and row.payment_received
	)
	if not matches:
		frappe.throw(
			_(
				"Payment {0} cannot be linked to {1} for {2}. Link a received payment made by this user for this {3}."
			).format(payment, user.full_name or user.username, docname, _(doctype)),
			frappe.ValidationError,
		)
	for enrollment_doctype in ("LMS Enrollment", "LMS Batch Enrollment"):
		if frappe.db.exists(enrollment_doctype, {"payment": payment}):
			frappe.throw(
				_(
					"Payment {0} is already used by an enrollment. Link a payment that is not yet used."
				).format(payment),
				frappe.ValidationError,
			)
