"""The LMS Payment a callback is about: reading it, and recording that it was paid."""

import frappe
from frappe.utils import flt

from lms.lms import telemetry


def serialize_callbacks_without_the_constraint() -> None:
	"""A site carrying duplicate payment ids cannot take the unique constraint on
	LMS Payment.payment_id, and without it two callbacks for one gateway payment
	can be credited to different rows, which never lock each other.

	Take one lock every callback contends for instead. The DocType row of the
	table missing its constraint is an arbitrary choice, but it always exists and
	nothing else writes it outside a migrate. Payment callbacks then queue
	site-wide, which is coarse (and is why it only happens while the constraint
	is missing), but it puts them back in line, so the second one sees the first
	payment recorded."""
	# Imported here: lms_payment imports payments, which imports this module.
	from lms.lms.doctype.lms_payment.lms_payment import has_unique_payment_id

	if has_unique_payment_id():
		return

	frappe.db.get_value("DocType", "LMS Payment", "name", for_update=True)


def payment_already_recorded(data: dict) -> bool:
	"""A gateway retries a callback it never got an answer to. The money arrived
	once, so the enrollment and the coupon redemption stay as they are.

	for_update holds the payment row until this transaction ends, so two retries
	arriving together cannot both read it as unrecorded and both credit it."""
	recorded = frappe.db.get_value(
		"LMS Payment", data.payment, ["payment_received", "payment_id"], as_dict=True, for_update=True
	)
	recorded = recorded if isinstance(recorded, dict) else {}
	payment_id = data.get(get_payment_id(data))
	if recorded.get("payment_received"):
		if payment_id and payment_id != recorded.get("payment_id"):
			# A retried checkout reuses its row, so two gateway orders can pay for one row.
			frappe.log_error(
				title="A learner may have paid twice",
				message=f"LMS Payment {data['payment']} was paid as {recorded.get('payment_id')} and again as {payment_id}. Refund one of them.",
				defer_insert=True,
			)
		return True

	if not payment_id:
		return False

	# Imported here: lms_payment imports payments, which imports this module.
	from lms.lms.doctype.lms_payment.lms_payment import has_unique_payment_id

	if has_unique_payment_id():
		# Only sees callbacks that have already committed. Two arriving together are
		# kept apart by the unique constraint on payment_id, which is what makes
		# update_payment_details fail for whichever one loses.
		return bool(frappe.db.exists("LMS Payment", {"payment_id": payment_id}))

	# Without the constraint the callbacks queue on one lock instead. A plain read
	# could answer from a snapshot taken before that lock, as the gateway's own
	# request log insert takes one, and miss the callback that just committed.
	return bool(frappe.db.get_value("LMS Payment", {"payment_id": payment_id}, "name", for_update=True))


def refuse_payment(data: dict, reason: str) -> bool:
	frappe.log_error(
		title="Payment callback refused",
		message=f"LMS Payment {data.get('payment')} for {frappe.session.user}: {reason}",
	)
	return False


def get_payment_doc(payment_name: str) -> dict:
	return frappe.db.get_value(
		"LMS Payment",
		payment_name,
		[
			"name",
			"member",
			"coupon",
			"payment_for_document_type",
			"payment_for_document",
			"payment_for_certificate",
			"amount",
			"amount_with_gst",
		],
		as_dict=True,
	)


def update_payment_details(data: dict) -> None:
	payment_id = get_payment_id(data)

	frappe.db.set_value(
		"LMS Payment",
		data.payment,
		{
			"payment_received": 1,
			"payment_id": data.get(payment_id),
			"order_id": data.get("order_id"),
		},
	)
	telemetry.payment_received(data.payment)


def get_payment_id(data: dict) -> str:
	payment_gateway = data.get("payment_gateway")
	if payment_gateway == "Razorpay":
		payment_id = "razorpay_payment_id"
	elif "Stripe" in payment_gateway:
		payment_id = "stripe_token_id"
	else:
		payment_id = "order_id"
	return payment_id


def get_payment_total(payment_doc: dict) -> float:
	return flt(payment_doc.amount_with_gst) or flt(payment_doc.amount)
