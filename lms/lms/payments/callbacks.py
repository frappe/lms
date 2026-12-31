"""What happens when a payment gateway calls back: check the money really arrived for this
checkout, record it once, then enroll the buyer."""

import json
import time

import frappe
from frappe.model.document import Document
from frappe.utils import flt

from lms.lms.payments.enrollment import complete_enrollment
from lms.lms.payments.razorpay import RazorpayUnavailableError, verify_razorpay_payment
from lms.lms.payments.records import (
	get_payment_total,
	payment_already_recorded,
	refuse_payment,
	serialize_callbacks_without_the_constraint,
	update_payment_details,
)


def update_payment_record(doctype: str, docname: str) -> None:
	data = get_payment_callback_data(doctype, docname)

	if not data or not data.get("payment"):
		return

	serialize_callbacks_without_the_constraint()

	if payment_already_recorded(data):
		return

	try:
		if not is_payment_for_this_checkout(data, doctype, docname):
			return
	except RazorpayUnavailableError:
		queue_payment_recheck(data, doctype, docname, frappe.flags.payment_recheck or 0)
		return

	try:
		update_payment_details(data)
	except Exception as e:
		if not frappe.db.is_unique_key_violation(e):
			raise
		# Another callback for the same gateway payment reached this first and is
		# crediting a different LMS Payment row. LMS Payment.payment_id is unique
		# precisely so that only one of them can.
		return

	complete_enrollment(data.payment, doctype, docname)


def get_payment_callback_data(doctype: str, docname: str) -> dict | None:
	"""The payload of the callback being handled, which is the only thing that
	says which payment the money arrived for.

	Only some gateways publish it, so fall back to the document's latest request.
	That fallback picks the wrong payment when a learner has an unpaid checkout
	open, which is why payment_already_recorded double-checks the gateway's own
	payment id before anything is credited."""
	data = frappe.flags.data

	if data and data.get("payment"):
		return frappe._dict(data)

	if frappe.session.user == "Guest":
		return get_unrecorded_request(doctype, docname)

	request = get_integration_requests(doctype, docname)

	if not request:
		return None

	return frappe._dict(json.loads(request[0].data))


def get_unrecorded_request(doctype: str, docname: str) -> dict | None:
	"""The newest charge for this item that a gateway completed and no payment records yet.
	A cross-site return (Paytm's) or a lost session leaves no user to look the request up by."""
	filters = {"reference_doctype": doctype, "reference_docname": docname, "status": "Completed"}
	for raw in frappe.get_all(
		"Integration Request", filters, pluck="data", order_by="creation desc", limit=20
	):
		data = frappe.parse_json(raw or "{}")
		if frappe.db.exists("LMS Payment", {"name": data.get("payment") or "", "payment_received": 0}):
			return frappe._dict(data)
	return None


def is_payment_for_this_checkout(data: dict, doctype: str, docname: str) -> bool:
	"""The callback payload is built from the Integration Request, which the
	browser can amend, so only the LMS Payment row and the gateway's own record
	are trusted here."""
	payment = frappe.db.get_value(
		"LMS Payment",
		data.payment,
		[
			"name",
			"member",
			"payment_for_document_type",
			"payment_for_document",
			"currency",
			"amount",
			"amount_with_gst",
		],
		as_dict=True,
	)

	if not payment or payment.payment_for_document_type != doctype or payment.payment_for_document != docname:
		return refuse_payment(data, "The LMS Payment does not belong to this document.")

	if not data.get("razorpay_payment_id") and data.get("payment_gateway") != "Razorpay":
		# No gateway lookup backs this callback, so no other user may complete it, and only
		# a charge the gateway completed at its full price counts.
		if frappe.session.user not in (payment.member, "Guest"):
			return refuse_payment(data, "The LMS Payment does not belong to this user.")
		return verify_gateway_request(data, payment)

	# Razorpay confirms the money arrived for this payment's order, so the callback
	# completes it whoever's session carries it: the buyer may have been logged out
	# by then, or the callback may arrive as Guest. complete_enrollment credits
	# payment.member, never the session.
	return verify_razorpay_payment(data, payment)


# What a checkout asked its gateway to charge, and what for.
CHARGE_FIELDS = ("amount", "currency", "payment", "reference_doctype", "reference_docname")


def keep_requested_charge(doc: Document, method: str | None = None) -> None:
	"""Integration Request: a gateway adds its answers to a checkout's request. The charge itself
	stays as first written, since `verify_gateway_request` compares it with the price."""
	before = doc.get_doc_before_save()
	if not before or before.reference_doctype not in ("LMS Course", "LMS Batch"):
		return
	# Razorpay stores the amount again in paise to capture it, and answers for its own payments.
	if before.integration_request_service == "Razorpay":
		return
	requested, updated = parse_request(before.data), parse_request(doc.data)
	kept = {field: value for field, value in updated.items() if field not in CHARGE_FIELDS}
	kept.update({field: requested[field] for field in CHARGE_FIELDS if field in requested})
	if kept != updated:
		doc.data = frappe.as_json(kept)


def parse_request(data: str | None) -> dict:
	try:
		request = json.loads(data or "{}")
	except ValueError:
		return {}
	return request if isinstance(request, dict) else {}


def verify_gateway_request(data: dict, payment: dict) -> bool:
	"""The checkout page sends the amount it wants charged, and the gateway charges
	exactly what its Integration Request records. That request turns Completed only
	once the gateway confirms the charge, so it is what says how much arrived."""
	request = get_completed_request(payment)
	if not request:
		return refuse_payment(data, "No completed gateway request exists for this LMS Payment.")

	if (request.get("currency") or "").upper() != (payment.currency or "").upper():
		return refuse_payment(data, f"The gateway charged {request.get('currency')}, not {payment.currency}.")

	# Compared unrounded: the gateway truncates to cents, so an amount that rounds
	# to the price can still be charged a cent short. The checkout URL carries the
	# total as the float's own text, so a genuine one differs only in float noise.
	expected = flt(get_payment_total(payment))
	if abs(flt(request.get("amount")) - expected) > 1e-6:
		return refuse_payment(data, f"The gateway charged {request.get('amount')}, not {expected}.")

	return True


def get_completed_request(payment: dict) -> dict | None:
	"""The newest Completed Integration Request the member raised for this payment. One that names
	a Razorpay payment does not count here: verify_razorpay_payment asks Razorpay about it."""
	rows = frappe.get_all(
		"Integration Request",
		filters={
			"reference_doctype": payment.payment_for_document_type,
			"reference_docname": payment.payment_for_document,
			"owner": payment.member,
			"status": "Completed",
		},
		pluck="data",
		order_by="creation desc",
		limit=20,
	)
	for raw in rows:
		request = parse_request(raw)
		if "razorpay_payment_id" in request:
			continue
		if request.get("payment") == payment.name:
			return request
	return None


PAYMENT_RECHECKS = 3


def queue_payment_recheck(data: dict, doctype: str, docname: str, recheck: int = 0) -> None:
	"""The buyer has paid, so a lookup Razorpay could not answer is checked again
	from a background job rather than refused."""
	if recheck >= PAYMENT_RECHECKS:
		refuse_payment(data, "Razorpay could not be reached to verify it. Complete it by hand.")
		return
	frappe.enqueue(
		"lms.lms.payments.callbacks.recheck_payment",
		queue="long",
		enqueue_after_commit=True,
		data=dict(data),
		doctype=doctype,
		docname=docname,
		recheck=recheck + 1,
	)


def recheck_payment(data: dict, doctype: str, docname: str, recheck: int) -> None:
	time.sleep(60 * recheck)
	frappe.flags.data = frappe._dict(data)
	frappe.flags.payment_recheck = recheck
	try:
		update_payment_record(doctype, docname)
	finally:
		frappe.flags.data = None
		frappe.flags.payment_recheck = None


def get_integration_requests(doctype: str, docname: str) -> list[frappe._dict]:
	return frappe.get_all(
		"Integration Request",
		{
			"reference_doctype": doctype,
			"reference_docname": docname,
			"owner": frappe.session.user,
		},
		["data"],
		order_by="creation desc",
		limit=1,
	)
