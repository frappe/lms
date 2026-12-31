# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

import re
from typing import TypedDict

import frappe
from frappe import _
from frappe.email.doctype.email_template.email_template import get_email_template
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, cint, get_email_address, get_email_addresses, nowdate
from pypika import functions as fn

from lms.lms.learner_methods import allow_learners
from lms.lms.payments.checkout import Checkout, Kind, OrderSummary, get_billing_address, has_payment_gateway
from lms.lms.payments.gateways import get_field_meta
from lms.lms.student_view import batch_learners
from lms.lms.utils import get_lms_route

GSTIN_FORMAT = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$")
PAN_FORMAT = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
BILLING_FIELDS = ["billing_name", "source", "gstin", "pan", "member_consent"]
ADDRESS_META_FIELDS = ["address_line1", "address_line2", "city", "state", "country", "pincode", "phone"]


class LMSPayment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		address: DF.Link | None
		amount: DF.Currency
		amount_with_gst: DF.Currency
		billing_name: DF.Data
		coupon: DF.Link | None
		coupon_code: DF.Data | None
		currency: DF.Link
		discount_amount: DF.Currency
		gstin: DF.Data | None
		member: DF.Link
		member_consent: DF.Check
		order_id: DF.Data | None
		original_amount: DF.Currency
		pan: DF.Data | None
		payment_for_certificate: DF.Check
		payment_for_document: DF.DynamicLink
		payment_for_document_type: DF.Literal["", "LMS Course", "LMS Batch"]
		payment_id: DF.Data | None
		payment_received: DF.Check
		reminder_sent: DF.Check
		source: DF.Link | None
	# end: auto-generated types

	def validate(self) -> None:
		self.validate_source()
		self.validate_tax_ids()

	def validate_tax_ids(self) -> None:
		"""GSTIN and PAN belong to Indian addresses and have fixed formats."""
		if self.address and frappe.db.get_value("Address", self.address, "country") != "India":
			self.gstin = self.pan = None
		self.gstin = (self.gstin or "").strip().upper() or None
		self.pan = (self.pan or "").strip().upper() or None
		if self.gstin and not GSTIN_FORMAT.match(self.gstin):
			frappe.throw(_("Please enter a valid GST number."))
		if self.pan and not PAN_FORMAT.match(self.pan):
			frappe.throw(_("Please enter a valid PAN number."))
		if self.gstin and not self.pan:
			frappe.throw(_("Please enter a valid PAN number."))

	def validate_source(self) -> None:
		if self.source or self.flags.ignore_mandatory or self.is_exempt_from_source():
			return
		frappe.throw(_("Source is required."), frappe.MandatoryError)

	def is_exempt_from_source(self) -> bool:
		# Staff recording a payment on a student's behalf may not know where the student came from.
		# The flag lives only for that insert, so a later save inherits the exemption from a
		# row that was stored without a source; one stored with a source cannot drop it.
		previous = self.get_doc_before_save()
		if previous:
			return not previous.source
		return bool(self.flags.recorded_by_staff)


class BillingDetails(TypedDict):
	access: bool
	message: str
	address: dict | None
	has_gateway: bool
	can_preview: bool
	billing_field_meta: dict


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_billing_details(kind: Kind, name: str) -> BillingDetails:
	"""Whether the caller may buy this course, batch or certificate now, with their saved billing address."""
	checkout = Checkout(kind, name)
	message = checkout.access_message if checkout.has_access else checkout.refusal
	field_meta = {
		**get_field_meta("LMS Payment", BILLING_FIELDS),
		**get_field_meta("Address", ADDRESS_META_FIELDS),
	}
	# Staff may record a payment without a source; a buyer may not.
	field_meta["source"]["reqd"] = 1
	return {
		"access": not message,
		"message": message or "",
		"address": get_billing_address(),
		"has_gateway": has_payment_gateway(),
		"can_preview": checkout.kind == "course" and checkout.is_author,
		"billing_field_meta": field_meta,
	}


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
@rate_limit(limit=120, seconds=60 * 60, user_based=True)
def get_order_summary(
	kind: Kind, name: str, coupon: str | None = None, country: str | None = None
) -> OrderSummary:
	"""The caller's price for a course, batch or certificate on sale: country price, coupon and GST."""
	checkout = Checkout(kind, name)
	checkout.check_for_sale()
	return checkout.get_summary(coupon, country)


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=120, seconds=60 * 60, user_based=True)
def checkout(
	kind: Kind, name: str, address: dict, coupon: str | None = None, expected_total: float | None = None
) -> str:
	"""Buy a course, batch or certificate as the caller: the gateway URL, or where to go when nothing is due."""
	return Checkout(kind, name).start(address, coupon, expected_total)


UNIQUE_PAYMENT_ID = "unique_payment_id"


def on_doctype_update() -> None:
	add_unique_payment_id_constraint()


def add_unique_payment_id_constraint() -> None:
	"""One gateway payment belongs to one LMS Payment. Two callbacks for the same
	payment id can be resolved to different rows, which do not lock each other,
	so the constraint is what stops both being credited.

	A site that already carries duplicates (the very bug this prevents) keeps
	its rows and is told, rather than having a migration decide which payment was
	really charged. It gets a plain index for the duplicate lookup, and
	update_payment_record falls back to serializing callbacks until the
	constraint can be added. Runs on every migrate, so cleaning the duplicates up
	is all an operator has to do."""
	if has_unique_payment_id():
		return

	duplicates = get_duplicate_payment_ids()

	if duplicates:
		frappe.log_error(
			title="Duplicate payment ids block a unique constraint on LMS Payment",
			message="More than one LMS Payment row shares a payment id: "
			+ ", ".join(duplicates)
			+ ".\nUntil the duplicates are removed, every payment callback for a course or batch "
			"is serialized to keep one gateway payment from crediting two of them. Keep the "
			"payment that was really charged and the next migrate will add the constraint.",
			defer_insert=True,
		)
		frappe.db.add_index("LMS Payment", ["payment_id"])
		return

	frappe.db.add_unique("LMS Payment", ["payment_id"])


def has_unique_payment_id() -> bool:
	return bool(frappe.db.has_index("tabLMS Payment", UNIQUE_PAYMENT_ID))


def get_duplicate_payment_ids() -> list[str]:
	payment = frappe.qb.DocType("LMS Payment")
	return (
		frappe.qb.from_(payment)
		.select(payment.payment_id)
		.where(payment.payment_id.notnull() & (payment.payment_id != ""))
		.groupby(payment.payment_id)
		.having(fn.Count(payment.name) > 1)
	).run(pluck=True)


def send_payment_reminder() -> None:
	"""Daily: one reminder per learner and course or batch left unpaid since yesterday. One
	failing leaves the others, and a re-run reminds nobody twice."""
	outgoing_email_account = frappe.get_cached_value(
		"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name"
	)

	if not (outgoing_email_account or frappe.conf.get("mail_login")):
		return

	incomplete_payments = frappe.get_all(
		"LMS Payment",
		{
			"payment_received": 0,
			"reminder_sent": 0,
			"creation": [">", add_days(nowdate(), -1)],
			"payment_for_document_type": ["in", allowed_payment_types()],
		},
		[
			"name",
			"member",
			"payment_for_document",
			"payment_for_document_type",
			"billing_name",
			"payment_for_certificate",
		],
	)
	unique = {(p.member, p.payment_for_document_type, p.payment_for_document): p for p in incomplete_payments}
	for payment in unique.values():
		frappe.db.savepoint("payment_reminder")
		try:
			remind(payment)
		except Exception:
			frappe.db.rollback(save_point="payment_reminder")
			frappe.log_error(title=f"Could not send the payment reminder for {payment.name}")


def remind(payment: frappe._dict) -> None:
	"""Mail the reminder unless paid since or sold out, and mark the learner's unpaid rows for it."""
	if not has_paid_later(payment) and not is_batch_sold_out(payment):
		send_mail(payment)
	frappe.db.set_value(
		"LMS Payment",
		{
			"member": payment.member,
			"payment_for_document_type": payment.payment_for_document_type,
			"payment_for_document": payment.payment_for_document,
			"payment_received": 0,
		},
		"reminder_sent",
		1,
		update_modified=False,
	)


def allowed_payment_types() -> list[str]:
	send_batch_reminders = frappe.db.get_single_value("LMS Settings", "send_payment_reminders_for_batch")
	send_course_reminders = frappe.db.get_single_value("LMS Settings", "send_payment_reminders_for_course")

	allowed_types = []
	if send_batch_reminders:
		allowed_types.append("LMS Batch")

	if send_course_reminders:
		allowed_types.append("LMS Course")

	return allowed_types


def has_paid_later(payment: frappe._dict) -> str | None:
	return frappe.db.exists(
		"LMS Payment",
		{
			"member": payment.member,
			"payment_received": 1,
			"payment_for_document": payment.payment_for_document,
			"payment_for_document_type": payment.payment_for_document_type,
		},
	)


def is_batch_sold_out(payment: frappe._dict) -> bool:
	if payment.payment_for_document_type == "LMS Batch":
		seat_count = cint(frappe.get_cached_value("LMS Batch", payment.payment_for_document, "seat_count"))
		number_of_students = frappe.db.count(
			"LMS Batch Enrollment", batch_learners(payment.payment_for_document)
		)

		if seat_count and seat_count <= number_of_students:
			return True

	return False


def billing_type(payment: frappe._dict) -> str:
	"""What the billing page calls this purchase: certificate, course or batch."""
	if payment.payment_for_certificate:
		return "certificate"
	return payment.payment_for_document_type.split(" ")[-1].lower()


def send_mail(payment: frappe._dict) -> None:
	subject = _("Complete Your Enrollment - Don't miss out!")
	template = "payment_reminder"
	custom_template = frappe.db.get_single_value("LMS Settings", "payment_reminder_template")

	args = {
		"billing_name": payment.billing_name,
		"type": payment.payment_for_document_type.split(" ")[-1].lower(),
		"title": frappe.db.get_value(
			payment.payment_for_document_type, payment.payment_for_document, "title"
		),
		"link": get_lms_route(f"billing/{billing_type(payment)}/{payment.payment_for_document}"),
	}

	if custom_template:
		email_template = get_email_template(custom_template, args)
		subject = email_template.get("subject")
		content = email_template.get("message")

	instructors = frappe.get_all(
		"Course Instructor",
		{
			"parenttype": payment.payment_for_document_type,
			"parent": payment.payment_for_document,
		},
		pluck="instructor",
	)

	frappe.sendmail(
		recipients=get_email_address(payment.member),
		# Bcc: a learner must not see the instructors' addresses.
		bcc=list(get_email_addresses(instructors)),
		subject=subject,
		template=template if not custom_template else None,
		content=content if custom_template else None,
		args=args,
		header=[subject, "green"],
		retry=3,
	)
