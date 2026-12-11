"""Giving a buyer what they paid for."""

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.doctype.lms_enrollment.lms_enrollment import save_unless_enrolled
from lms.lms.payments.records import get_payment_doc, get_payment_total


def complete_enrollment(payment_name: str, doctype: str, docname: str) -> None:
	payment_doc = get_payment_doc(payment_name)

	if not payment_doc:
		frappe.log_error(
			title="Payment record missing while completing enrollment",
			message=f"LMS Payment {payment_name} was not found for {doctype} {docname}.",
			defer_insert=True,
		)
		frappe.throw(_("We could not find your payment record. Please contact the administrator."))

	report_second_payment(payment_doc)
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


def report_second_payment(payment_doc: dict) -> None:
	"""Two checkouts left open can both be paid, and the second buys nothing: only an
	operator can refund it, so tell them."""
	earlier = frappe.db.get_value(
		"LMS Payment",
		{
			"name": ("!=", payment_doc.name),
			"member": payment_doc.member,
			"payment_for_document_type": payment_doc.payment_for_document_type,
			"payment_for_document": payment_doc.payment_for_document,
			"payment_for_certificate": payment_doc.payment_for_certificate,
			"payment_received": 1,
		},
	)
	if earlier:
		frappe.log_error(
			title="A learner may have paid twice",
			message=f"LMS Payment {payment_doc.name} pays for the same item as {earlier}. Refund one of them.",
			defer_insert=True,
		)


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


def update_coupon_redemption(payment_doc: dict) -> None:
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


def handle_usage_limit_overshoot(payment_doc: dict, redemption_count: int, usage_limit: int) -> None:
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


def enroll_in_course(course: str, payment_name: str, member: str) -> None:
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


def update_certificate_purchase(course: str, payment_name: str, member: str) -> None:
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
