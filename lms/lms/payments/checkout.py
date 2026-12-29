"""Checkout: what an order costs, and starting its payment."""

from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Literal, TypedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, fmt_money, get_email_address

from lms.lms import telemetry
from lms.lms.access.batch import is_batch_staff
from lms.lms.access.course import can_edit_course
from lms.lms.doctype.lms_batch.lms_batch import is_enrollment_open
from lms.lms.doctype.lms_program.lms_program import check_course_order
from lms.lms.payments.coupons import apply_coupon, get_gst, hold_coupon
from lms.lms.payments.enrollment import complete_enrollment
from lms.lms.pricing import get_billing_country, get_price, own_address
from lms.lms.student_view import batch_learners
from lms.lms.utils import get_lms_route

if TYPE_CHECKING:
	from lms.lms.doctype.lms_payment.lms_payment import LMSPayment


GATEWAY_NOT_CONFIGURED_TITLE = "Payment Gateway Not Configured"


Kind = Literal["course", "batch", "certificate"]


KINDS = ("course", "batch", "certificate")


# The only Address fields a buyer sets; the rest (links, flags, owner fields) stay server-owned.
ADDRESS_FIELDS = ("address_line1", "address_line2", "city", "state", "country", "pincode", "phone")


COURSE_FIELDS = [
	"name",
	"title",
	"published",
	"paid_course",
	"paid_certificate",
	"course_price as amount",
	"currency",
	"enable_country_prices",
	"disable_self_learning",
	"upcoming",
]


BATCH_FIELDS = ["name", "title", "published", "paid_batch", "amount", "currency", "enable_country_prices"]


class OrderSummary(TypedDict):
	title: str
	name: str
	currency: str
	original_amount: float
	original_amount_formatted: str
	discount_amount: float
	discount_amount_formatted: str
	coupon: str | None
	amount: float
	gst_applied: float
	gst_amount_formatted: str
	total_amount: float
	total_amount_formatted: str


@dataclass
class Checkout:
	"""The caller buying a course, a course's certificate, or a batch."""

	kind: Kind
	name: str

	def __post_init__(self) -> None:
		if self.kind not in KINDS:
			frappe.throw(_("You can buy a course, a batch or a certificate."))

	@property
	def doctype(self) -> str:
		return "LMS Batch" if self.kind == "batch" else "LMS Course"

	@property
	def for_certificate(self) -> bool:
		return self.kind == "certificate"

	@cached_property
	def item(self) -> frappe._dict:
		fields = BATCH_FIELDS if self.kind == "batch" else COURSE_FIELDS
		item = frappe.db.get_value(self.doctype, self.name, fields, as_dict=True)
		# Hidden and missing read the same, so the answer does not tell which names exist.
		if not item or not (item.published or self.is_author):
			frappe.throw(_("This {0} does not exist.").format(_(self.kind)), frappe.DoesNotExistError)
		return item

	@cached_property
	def is_enrolled_in_course(self) -> bool:
		return bool(frappe.db.exists("LMS Enrollment", {"member": frappe.session.user, "course": self.name}))

	@property
	def has_access(self) -> bool:
		"""Whether the caller already holds what this checkout sells."""
		member = frappe.session.user
		if self.for_certificate:
			filters = {"member": member, "course": self.name, "purchased_certificate": 1}
			return bool(frappe.db.exists("LMS Enrollment", filters))
		if self.kind == "course":
			return self.is_enrolled_in_course
		return bool(frappe.db.exists("LMS Batch Enrollment", {"member": member, "batch": self.name}))

	@property
	def access_message(self) -> str:
		if self.for_certificate:
			return _("You have already purchased the certificate for this course.")
		return _("You are already enrolled for this {0}.").format(_(self.kind))

	@property
	def refusal(self) -> str | None:
		"""Why this cannot be sold now, or None."""
		if not self.is_for_sale:
			return _("This {0} is not for sale.").format(_(self.kind))
		if self.kind == "batch":
			return self.batch_refusal
		if self.for_certificate and self.item.paid_course and not self.is_enrolled_in_course:
			return _("Enroll in the course before buying its certificate.")
		return self.course_refusal

	@property
	def course_refusal(self) -> str | None:
		"""The enrollment rules a payment lets past, so they are asked before it is taken."""
		if self.is_enrolled_in_course:
			return None
		if self.item.disable_self_learning:
			return _("Contact the Administrator to enroll for this course")
		if self.item.upcoming and not self.is_author:
			return _("This course is not open for enrollment yet.")
		return None

	@property
	def is_for_sale(self) -> bool:
		paid_field = {"course": "paid_course", "certificate": "paid_certificate", "batch": "paid_batch"}
		if not self.item.get(paid_field[self.kind]):
			return False
		# An author previews their own draft checkout.
		return bool(self.item.published or self.is_author)

	@cached_property
	def is_author(self) -> bool:
		return is_batch_staff(self.name) if self.kind == "batch" else can_edit_course(self.name)

	@property
	def batch_refusal(self) -> str | None:
		seat_count = cint(frappe.db.get_value("LMS Batch", self.name, "seat_count"))
		# No seat count means no limit.
		if seat_count and frappe.db.count("LMS Batch Enrollment", batch_learners(self.name)) >= seat_count:
			return _("Batch is sold out.")
		if not is_enrollment_open(self.name):
			return _("Enrollment for this batch is closed.")
		return None

	@property
	def redirect_url(self) -> str:
		if self.for_certificate:
			return get_lms_route(f"courses/{self.name}/certification")
		return get_lms_route(f"{'batches' if self.kind == 'batch' else 'courses'}/{self.name}")

	def check_for_sale(self) -> None:
		if refusal := self.refusal:
			frappe.throw(refusal)
		# A certificate enrolls its buyer too, so it waits for the program's earlier courses.
		enrolls = self.kind == "course" or (self.for_certificate and not self.is_enrolled_in_course)
		if enrolls and not self.is_author:
			check_course_order(self.name, frappe.session.user)

	def get_summary(self, coupon: str | None = None, country: str | None = None) -> OrderSummary:
		"""The price for the caller's billing country, less the coupon, plus GST."""
		item = self.item
		# Resolved once, so the price and the GST cannot follow different countries.
		country = get_billing_country(country)
		amount, currency = get_price(
			self.doctype, self.name, item.amount, item.currency, item.enable_country_prices, country
		)
		discount, coupon_name = 0, None
		if coupon:
			discount, _subtotal, coupon_name = apply_coupon(
				self.doctype, self.name, coupon, amount, currency, item.currency
			)
		subtotal = max(flt(amount) - flt(discount), 0)
		# In cents: the gateway truncates what is past them, then fails to match the payment.
		subtotal = flt(subtotal, 2)
		gst = flt(get_gst(subtotal, currency, country), 2)
		total = flt(subtotal + gst, 2)
		return frappe._dict(
			{
				"title": item.title,
				"name": item.name,
				"currency": currency,
				"original_amount": amount,
				"original_amount_formatted": format_price(amount, currency),
				"discount_amount": discount,
				"discount_amount_formatted": format_price(discount, currency),
				"coupon": coupon_name,
				"amount": subtotal,
				"gst_applied": gst,
				"gst_amount_formatted": format_price(gst, currency),
				"total_amount": total,
				"total_amount_formatted": format_price(total, currency),
			}
		)

	def start(self, address: dict, coupon: str | None = None, expected_total: float | None = None) -> str:
		"""Record the caller's payment and return the gateway's URL, or where to go next.
		A total the buyer saw that differs from today's is refused, so nobody pays an unseen price."""
		address = clean_address(address)
		validate_billing_consent(address)
		# The price and its GST follow this checkout's billing country, not an older address.
		if not address.country:
			frappe.throw(_("Please select the country of your billing address."))

		# A stale tab or the back button: paying again would charge twice and grant nothing.
		if self.has_access:
			save_address(address)
			return self.redirect_url

		self.check_for_sale()
		summary = self.get_summary(coupon, address.country)
		if expected_total is not None and flt(expected_total, 2) != summary["total_amount"]:
			frappe.throw(
				_("The price changed to {0}. Please review it and try again.").format(
					summary["total_amount_formatted"]
				)
			)
		# Resolved before any write, so a misconfigured gateway leaves no orphan rows.
		gateway = frappe.db.get_single_value("LMS Settings", "payment_gateway")
		controller = get_controller(gateway) if summary["total_amount"] > 0 else None
		payment = self.record_payment(address, summary, coupon)

		if not controller:
			frappe.db.set_value("LMS Payment", payment.name, "payment_received", 1)
			telemetry.payment_received(payment.name)
			complete_enrollment(payment.name, self.doctype, self.name)
			return self.redirect_url

		# No order_id: the controller creates the order itself, so there is one Integration Request.
		return controller.get_payment_url(
			amount=summary["total_amount"],
			title=f"Payment for {self.doctype} {summary['title']} {self.name}",
			description=f"{address.billing_name}'s payment for {summary['title']}",
			reference_doctype=self.doctype,
			reference_docname=self.name,
			payer_email=get_email_address(),
			payer_name=address.billing_name,
			currency=summary["currency"],
			payment_gateway=gateway,
			redirect_to=self.redirect_url,
			payment=payment.name,
			receipt=payment.name,
			# Razorpay captures the order's amount itself, as soon as it is authorized.
			payment_capture=1,
		)

	def record_payment(
		self, address: frappe._dict, summary: OrderSummary, coupon: str | None = None
	) -> "LMSPayment":
		order = {
			"member": frappe.session.user,
			"payment_for_document_type": self.doctype,
			"payment_for_document": self.name,
			"payment_for_certificate": int(self.for_certificate),
			"currency": summary["currency"],
			"original_amount": summary["original_amount"],
			"discount_amount": summary["discount_amount"],
			"amount": summary["amount"],
			"amount_with_gst": summary["total_amount"] if summary["gst_applied"] else 0,
			"coupon": summary["coupon"],
		}
		# A retry at the same price reuses the unpaid row: an order the gateway already made for
		# it still names it as receipt and charges its amount, so a late payment is still credited.
		unpaid = frappe.get_all(
			"LMS Payment", {**order, "payment_received": 0}, pluck="name", order_by="creation desc", limit=1
		)
		holds_coupon = bool(summary["coupon"]) and hold_coupon(summary["coupon"], order)
		# Locked, so a second tab's checkout waits for this one instead of failing on a stale row.
		# With the coupon held, a row its callback holds is passed over, as that waits for the coupon.
		if unpaid and not frappe.db.get_value(
			"LMS Payment", unpaid[0], "name", for_update=True, skip_locked=holds_coupon
		):
			unpaid = None
		payment = frappe.get_doc("LMS Payment", unpaid[0], for_update=True) if unpaid else None
		# A callback may have paid the row while this checkout waited for its lock.
		if not payment or payment.get("payment_received"):
			payment = frappe.new_doc("LMS Payment")
		payment.update(
			{
				**order,
				"billing_name": address.billing_name,
				"address": save_address(address),
				"coupon_code": coupon if summary["coupon"] else None,
				"gstin": address.gstin,
				"pan": address.pan,
				"source": address.source,
				"member_consent": cint(address.member_consent),
			}
		)
		# nosemgrep: lms-unjustified-ignore-permissions - learners hold no DocPerm on LMS Payment; the server priced this row
		payment.save(ignore_permissions=True)
		return payment


def format_price(amount: float, currency: str) -> str:
	"""Whole units, with cents only when there are some."""
	return fmt_money(amount, 2 if flt(amount, 2) % 1 else 0, currency)


def has_payment_gateway() -> bool:
	gateway = frappe.db.get_single_value("LMS Settings", "payment_gateway")
	return (
		bool(gateway)
		and "payments" in frappe.get_installed_apps()
		and bool(frappe.db.exists("Payment Gateway", gateway))
	)


def validate_billing_consent(address: frappe._dict) -> None:
	if not address.member_consent:
		frappe.throw(_("Please provide your consent to proceed with the payment."))
	if address.country == "India" and not address.state:
		frappe.throw(_("Please select your state."))


def get_controller(payment_gateway: str | None) -> Document:
	validate_payment_gateway(payment_gateway)

	from payments.utils import get_payment_gateway_controller

	return get_payment_gateway_controller(payment_gateway)


def validate_payment_gateway(payment_gateway: str | None) -> None:
	"""Fail with an actionable message instead of a permission error from the payments app."""
	if "payments" not in frappe.get_installed_apps():
		frappe.throw(
			_("The Payments app is not installed. Please contact the administrator."),
			title=_(GATEWAY_NOT_CONFIGURED_TITLE),
		)

	if not payment_gateway:
		frappe.throw(
			_("No payment gateway is configured. Please contact the administrator."),
			title=_(GATEWAY_NOT_CONFIGURED_TITLE),
		)

	if not frappe.db.exists("Payment Gateway", payment_gateway):
		frappe.throw(
			_("The configured payment gateway {0} does not exist. Please contact the administrator.").format(
				frappe.bold(payment_gateway)
			),
			title=_(GATEWAY_NOT_CONFIGURED_TITLE),
		)


def clean_address(address: dict) -> frappe._dict:
	"""The buyer's billing fields, as strings, and nothing else."""
	if not isinstance(address, dict):
		frappe.throw(_("The billing address must be an object."))
	keys = (*ADDRESS_FIELDS, "billing_name", "gstin", "pan", "source")
	cleaned = frappe._dict({key: address[key] for key in keys if isinstance(address.get(key), str)})
	cleaned.member_consent = cint(address.get("member_consent"))
	return cleaned


def get_billing_address() -> dict | None:
	"""The caller's saved billing address."""
	return frappe.db.get_value(
		"Address",
		own_address(),
		["name", "address_title as billing_name", *ADDRESS_FIELDS],
		as_dict=True,
	)


def save_address(address: frappe._dict) -> str:
	filters = own_address()
	if frappe.db.exists("Address", filters):
		address_doc = frappe.get_last_doc("Address", filters=filters)
	else:
		address_doc = frappe.new_doc("Address")

	address_doc.update({key: address.get(key) for key in ADDRESS_FIELDS})
	address_doc.update(
		{
			"address_title": frappe.db.get_value("User", frappe.session.user, "full_name"),
			"address_type": "Billing",
			"is_primary_address": 1,
			"email_id": filters["email_id"],
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own billing address, limited to ADDRESS_FIELDS
	address_doc.save(ignore_permissions=True)
	return address_doc.name
