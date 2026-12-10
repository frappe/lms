"""What happens when a payment gateway calls back: check the money really arrived for this
checkout, record it once, then enroll the buyer."""

import json
import time

import frappe
import requests
from frappe import _
from frappe.utils import cint, flt

from lms.lms import telemetry
from lms.lms.doctype.lms_enrollment.lms_enrollment import save_unless_enrolled


def update_payment_record(doctype: str, docname: str):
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

	request = get_integration_requests(doctype, docname)

	if not request:
		return None

	return frappe._dict(json.loads(request[0].data))


def serialize_callbacks_without_the_constraint():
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
	if frappe.db.get_value("LMS Payment", data.payment, "payment_received", for_update=True):
		return True

	payment_id = data.get(get_payment_id(data))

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
		# No gateway lookup backs this callback, so only the payment's own member may
		# complete it, and only for a charge the gateway completed at its full price.
		if payment.member != frappe.session.user:
			return refuse_payment(data, "The LMS Payment does not belong to this user.")
		return verify_gateway_request(data, payment)

	# Razorpay confirms the money arrived for this payment's order, so the callback
	# completes it whoever's session carries it: the buyer may have been logged out
	# by then, or the callback may arrive as Guest. complete_enrollment credits
	# payment.member, never the session.
	return verify_razorpay_payment(data, payment)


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
	"""The newest Completed Integration Request the member raised for this payment."""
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
		try:
			request = json.loads(raw or "{}")
		except ValueError:
			continue
		if isinstance(request, dict) and request.get("payment") == payment.name:
			return request
	return None


def verify_razorpay_payment(data: dict, payment: dict) -> bool:
	payment_id = data.get("razorpay_payment_id")
	if not payment_id or not isinstance(payment_id, str):
		return refuse_payment(data, "The callback carries no Razorpay payment id.")

	try:
		client = get_razorpay_client()
		gateway_payment = frappe._dict(fetch_from_razorpay(client.payment.fetch, payment_id))
		order = None
		if gateway_payment.order_id:
			order = frappe._dict(fetch_from_razorpay(client.order.fetch, gateway_payment.order_id))
	except RazorpayUnavailableError:
		raise
	except Exception:
		return refuse_payment(data, f"Razorpay lookup failed:\n{frappe.get_traceback()}")

	mismatch = get_razorpay_mismatch(gateway_payment, order, payment)
	if mismatch:
		return refuse_payment(data, mismatch)

	data.order_id = order.id
	return True


RAZORPAY_LOOKUP_ATTEMPTS = 3
PAYMENT_RECHECKS = 3


class RazorpayUnavailableError(Exception):
	pass


def queue_payment_recheck(data: dict, doctype: str, docname: str, recheck: int = 0):
	"""The buyer has paid, so a lookup Razorpay could not answer is checked again
	from a background job rather than refused."""
	if recheck >= PAYMENT_RECHECKS:
		refuse_payment(data, "Razorpay could not be reached to verify it. Complete it by hand.")
		return
	frappe.enqueue(
		"lms.lms.payment_callbacks.recheck_payment",
		queue="long",
		enqueue_after_commit=True,
		data=dict(data),
		doctype=doctype,
		docname=docname,
		recheck=recheck + 1,
	)


def recheck_payment(data: dict, doctype: str, docname: str, recheck: int):
	time.sleep(60 * recheck)
	frappe.flags.data = frappe._dict(data)
	frappe.flags.payment_recheck = recheck
	try:
		update_payment_record(doctype, docname)
	finally:
		frappe.flags.data = None
		frappe.flags.payment_recheck = None


def fetch_from_razorpay(fetch, record_id: str) -> dict:
	"""Retry the lookup while Razorpay is unreachable or failing on its side, so a
	paid checkout is not refused over a blip. An unknown id is refused at once."""
	from razorpay.errors import GatewayError, ServerError

	for attempt in range(RAZORPAY_LOOKUP_ATTEMPTS):
		try:
			return fetch(record_id)
		except (GatewayError, ServerError, requests.ConnectionError, requests.Timeout) as e:
			if attempt == RAZORPAY_LOOKUP_ATTEMPTS - 1:
				raise RazorpayUnavailableError(str(e)) from e
			time.sleep(attempt + 1)


def get_razorpay_client():
	from payments.utils import get_payment_gateway_controller

	controller = get_payment_gateway_controller("Razorpay")
	controller.init_client()
	return controller.client


def get_razorpay_mismatch(gateway_payment: dict, order: dict | None, payment: dict) -> str | None:
	if gateway_payment.status not in ("authorized", "captured"):
		return f"Razorpay payment status is {gateway_payment.status}."

	if not order or order.receipt != payment.name:
		return f"Razorpay order {gateway_payment.order_id} was not created for LMS Payment {payment.name}."

	if (gateway_payment.currency or "").upper() != (payment.currency or "").upper():
		return f"Razorpay payment currency {gateway_payment.currency} does not match {payment.currency}."

	expected = flt(get_payment_total(payment)) * 100
	if abs(cint(gateway_payment.amount) - expected) >= 1:
		return f"Razorpay payment amount {gateway_payment.amount} does not match {expected}."


def refuse_payment(data: dict, reason: str) -> bool:
	frappe.log_error(
		title="Payment callback refused",
		message=f"LMS Payment {data.get('payment')} for {frappe.session.user}: {reason}",
	)
	return False


def complete_enrollment(payment_name: str, doctype: str, docname: str):
	payment_doc = get_payment_doc(payment_name)

	if not payment_doc:
		frappe.log_error(
			title="Payment record missing while completing enrollment",
			message=f"LMS Payment {payment_name} was not found for {doctype} {docname}.",
			defer_insert=True,
		)
		frappe.throw(_("We could not find your payment record. Please contact the administrator."))

	# The payments app logs a callback's error and commits, so a refused enrolment (the
	# batch filled up while the buyer paid) must not leave its course rows behind.
	frappe.db.savepoint("complete_enrollment")
	try:
		enroll_payer(payment_doc, doctype, docname)
		# Counted last: it locks the coupon row until the request commits, and
		# enrolling is the slower half of this transaction.
		update_coupon_redemption(payment_doc)
	except Exception:
		frappe.db.rollback(save_point="complete_enrollment")
		raise


def enroll_payer(payment_doc: dict, doctype: str, docname: str) -> None:
	# The payment's member, not the session: a callback can arrive as Guest or from
	# another session, and would otherwise enrol whoever carried it.
	member = payment_doc.member
	if payment_doc.payment_for_certificate:
		update_certificate_purchase(docname, payment_doc.name, member)
	elif doctype == "LMS Course":
		enroll_in_course(docname, payment_doc.name, member)
	else:
		from lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment import enroll_paid_member

		enroll_paid_member(docname, member, payment_doc.name)


def get_integration_requests(doctype: str, docname: str):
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


def get_payment_doc(payment_name: str) -> dict:
	return frappe.db.get_value(
		"LMS Payment",
		payment_name,
		["name", "member", "coupon", "payment_for_certificate", "amount", "amount_with_gst"],
		as_dict=True,
	)


def update_payment_details(data: dict):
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


def update_coupon_redemption(payment_doc: dict):
	"""Count one redemption against the coupon a completed payment used.

	Reached once per payment: payment_already_recorded turns a replayed callback
	away before it gets here."""
	if not payment_doc or not payment_doc.coupon:
		return

	# for_update locks the coupon row until this transaction ends, so the read
	# below and the write that follows cannot interleave with another redemption
	# and lose one of the two increments.
	coupon = frappe.db.get_value(
		"LMS Coupon",
		payment_doc.coupon,
		["usage_limit", "redemption_count"],
		as_dict=True,
		for_update=True,
	)

	if not coupon:
		return

	redemption_count = cint(coupon.redemption_count) + 1
	usage_limit = cint(coupon.usage_limit)

	if usage_limit and redemption_count > usage_limit:
		handle_usage_limit_overshoot(payment_doc, redemption_count, usage_limit)

	frappe.db.set_value("LMS Coupon", payment_doc.coupon, "redemption_count", redemption_count)


def handle_usage_limit_overshoot(payment_doc: dict, redemption_count: int, usage_limit: int):
	"""The usage limit is enforced before payment, so reaching it here means a
	redemption slipped through the window between that check and this payment
	completing. A fully discounted order has taken no money yet, so the limit is
	still enforceable there. Otherwise the learner has already paid: record the
	redemption regardless and surface the overshoot to the operator."""
	if not get_payment_total(payment_doc):
		frappe.throw(_("This coupon has reached its maximum usage limit."))

	# defer_insert keeps the Error Log write out of this transaction, so a
	# failure to log cannot roll back an enrollment the learner paid for.
	frappe.log_error(
		title="Coupon redeemed beyond its usage limit",
		message=f"Coupon {payment_doc.coupon} has {redemption_count} redemptions "
		f"against a usage limit of {usage_limit}.",
		defer_insert=True,
	)


def get_payment_total(payment_doc: dict) -> float:
	return flt(payment_doc.amount_with_gst) or flt(payment_doc.amount)


def enroll_in_course(course: str, payment_name: str, member: str):
	# A repeated payment callback is a no-op. The second of two concurrent callbacks
	# waits on the course lock and misses the first's row in its snapshot, so the
	# check below passes it; save_unless_enrolled then skips the duplicate.
	frappe.db.get_value("LMS Course", course, "name", for_update=True)

	if not frappe.db.exists("LMS Enrollment", {"member": member, "course": course}):
		enrollment = frappe.new_doc("LMS Enrollment")
		payment = frappe.db.get_value("LMS Payment", payment_name, ["name", "source"], as_dict=True)

		enrollment.update(
			{
				"member": member,
				"course": course,
				"payment": payment.name,
			}
		)
		# The member paid for this course, so it is theirs whoever's session the
		# callback arrived in.
		enrollment.flags.via_payment = True
		# nosemgrep: lms-unjustified-ignore-permissions - the gateway verified this member's payment for this course
		save_unless_enrolled(enrollment, ignore_permissions=True)


def update_certificate_purchase(course: str, payment_name: str, member: str):
	# The purchase is recorded on the enrollment, so a learner who bought
	# certification without enrolling first would otherwise pay for nothing:
	# set_value with filters updates no rows and reports no error.
	enroll_in_course(course, payment_name, member)

	frappe.db.set_value(
		"LMS Enrollment",
		{"member": member, "course": course},
		{
			"purchased_certificate": 1,
			"payment": payment_name,
		},
	)
