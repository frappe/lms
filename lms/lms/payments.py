from dataclasses import dataclass
from functools import cached_property
from typing import Literal, TypedDict

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, get_email_address, getdate

from lms.lms import telemetry
from lms.lms.access.batch import can_author_batch
from lms.lms.access.course import can_author_course
from lms.lms.branding import get_file_info
from lms.lms.doctype.lms_batch.lms_batch import is_enrollment_open
from lms.lms.pricing import get_price
from lms.lms.roles import MODERATOR_ROLES, STAFF_ROLES
from lms.lms.student_view import batch_learners
from lms.lms.utils import (
	complete_enrollment,
	get_billing_country,
	get_country_code,
	get_field_meta,
	get_lms_route,
)

GATEWAY_NOT_CONFIGURED_TITLE = "Payment Gateway Not Configured"
GST_RATE = 0.18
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
	"enable_certification",
	"course_price as amount",
	"currency",
	"enable_country_prices",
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
		if not item:
			frappe.throw(_("This {0} does not exist.").format(_(self.kind)), frappe.DoesNotExistError)
		return item

	@property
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
		return None

	@property
	def is_for_sale(self) -> bool:
		paid_field = {"course": "paid_course", "certificate": "paid_certificate", "batch": "paid_batch"}
		if not self.item.get(paid_field[self.kind]):
			return False
		# A paid flag left from a certificate that was turned off does not sell.
		if self.for_certificate and not self.item.enable_certification:
			return False
		# An author previews their own draft checkout.
		is_author = can_author_batch(self.name) if self.kind == "batch" else can_author_course(self.name)
		return bool(self.item.published or is_author)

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
		gst = get_gst(subtotal, currency, country)
		total = subtotal + gst
		return frappe._dict(
			{
				"title": item.title,
				"name": item.name,
				"currency": currency,
				"original_amount": amount,
				"original_amount_formatted": fmt_money(amount, 0, currency),
				"discount_amount": discount,
				"discount_amount_formatted": fmt_money(discount, 0, currency),
				"coupon": coupon_name,
				"amount": subtotal,
				"gst_applied": gst,
				"gst_amount_formatted": fmt_money(gst, 0, currency),
				"total_amount": total,
				"total_amount_formatted": fmt_money(total, 0, currency),
			}
		)

	def start(self, address: dict, coupon: str | None = None) -> str:
		"""Record the caller's payment and return the gateway's URL, or where to go next."""
		address = clean_address(address)
		# The price and its GST follow this checkout's billing country, not an older address.
		if not address.country:
			frappe.throw(_("Please select the country of your billing address."))

		# A stale tab or the back button: paying again would charge twice and grant nothing.
		if self.has_access:
			save_address(address)
			return self.redirect_url

		self.check_for_sale()
		summary = self.get_summary(coupon, address.country)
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
		)

	def record_payment(self, address: frappe._dict, summary: OrderSummary, coupon: str | None = None):
		payment = frappe.new_doc("LMS Payment")
		payment.update(
			{
				"member": frappe.session.user,
				"billing_name": address.billing_name,
				"address": save_address(address),
				"currency": summary["currency"],
				"original_amount": summary["original_amount"],
				"discount_amount": summary["discount_amount"],
				"amount": summary["amount"],
				"amount_with_gst": summary["total_amount"] if summary["gst_applied"] else 0,
				"coupon": summary["coupon"],
				"coupon_code": coupon if summary["coupon"] else None,
				"gstin": address.gstin,
				"pan": address.pan,
				"source": address.source,
				"payment_for_document_type": self.doctype,
				"payment_for_document": self.name,
				"payment_for_certificate": int(self.for_certificate),
				"member_consent": cint(address.member_consent),
			}
		)
		# nosemgrep: lms-unjustified-ignore-permissions - learners hold no DocPerm on LMS Payment; the server priced this row
		payment.insert(ignore_permissions=True)
		return payment


def get_controller(payment_gateway: str | None):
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


def get_gst(amount: float, currency: str, country: str | None) -> float:
	"""18% on an INR price billed to India, or bought from India: the country is typed by the buyer."""
	if currency != "INR" or not frappe.db.get_single_value("LMS Settings", "apply_gst"):
		return 0
	if country == "India" or get_country_code() == "India":
		return flt(amount) * GST_RATE
	return 0


def apply_coupon(
	doctype: str, docname: str, code: str, base_amount: float, currency: str, regular_currency: str
) -> tuple[float, float, str]:
	"""The discount, the price after it, and the coupon's name. Every refusal reads the
	same, so the answer does not tell which codes exist."""
	coupon = frappe.db.get_value(
		"LMS Coupon",
		{"code": code.strip().upper(), "enabled": 1},
		[
			"name",
			"expires_on",
			"usage_limit",
			"redemption_count",
			"discount_type",
			"percentage_discount",
			"fixed_amount_discount",
			"currency",
		],
		as_dict=True,
	)
	if not coupon or not is_coupon_usable(coupon, doctype, docname, currency, regular_currency):
		frappe.throw(_("This coupon code is not valid for this purchase."))

	discount = calculate_discount_amount(base_amount, coupon)
	return discount, max(flt(base_amount) - discount, 0), coupon.name


def is_coupon_usable(coupon: dict, doctype: str, docname: str, currency: str, regular_currency: str) -> bool:
	if coupon.expires_on and getdate(coupon.expires_on) < getdate():
		return False
	if coupon.usage_limit and cint(coupon.redemption_count) >= cint(coupon.usage_limit):
		return False
	# A fixed amount is in its own currency, or the regular price's, so it cannot come off another one.
	if coupon.discount_type == "Fixed Amount" and (coupon.currency or regular_currency) != currency:
		return False
	item = {"parent": coupon.name, "reference_doctype": doctype, "reference_name": docname}
	return bool(frappe.db.exists("LMS Coupon Item", item))


def calculate_discount_amount(base_amount: float, coupon: dict) -> float:
	discount = 0
	if coupon.discount_type == "Percentage":
		discount = flt(base_amount) * flt(coupon.percentage_discount) / 100
	elif coupon.discount_type == "Fixed Amount":
		discount = coupon.fixed_amount_discount
	return max(min(flt(discount), flt(base_amount)), 0)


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
		{"email_id": get_email_address()},
		["name", "address_title as billing_name", *ADDRESS_FIELDS],
		as_dict=True,
	)


def save_address(address: frappe._dict) -> str:
	email = get_email_address()
	filters = {"email_id": email}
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
			"email_id": email,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own billing address, limited to ADDRESS_FIELDS
	address_doc.save(ignore_permissions=True)
	return address_doc.name


@frappe.whitelist(methods=["GET"])
def get_payment_field_meta() -> dict:
	"""Labels and options of the LMS Payment fields the Transactions page shows, for Moderators."""
	frappe.only_for(MODERATOR_ROLES)
	return get_field_meta(
		"LMS Payment",
		[
			"member",
			"billing_name",
			"source",
			"payment_for_document_type",
			"payment_for_document",
			"currency",
			"amount",
			"amount_with_gst",
			"original_amount",
			"discount_amount",
			"coupon",
			"coupon_code",
			"address",
			"gstin",
			"pan",
			"payment_id",
			"order_id",
			"member_consent",
		],
	)


@frappe.whitelist(methods=["GET", "POST"])
def search_currencies(
	doctype: str,
	txt: str,
	searchfield: str | None = None,
	start: int = 0,
	page_len: int = 10,
	filters: dict | str | None = None,
) -> list:
	"""search_link `query` for the pricing pickers: LMS roles cannot read Currency."""
	frappe.only_for(STAFF_ROLES)
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))

	return frappe.get_all(
		"Currency",
		filters={"enabled": 1, "name": ["like", f"%{txt}%"]},
		fields=["name"],
		order_by="name",
		limit_start=cint(start),
		limit_page_length=min(cint(page_len) or 10, 50),
		as_list=True,
	)


@frappe.whitelist(methods=["GET"])
def get_payment_gateway_details(payment_gateway: str) -> dict:
	"""A payment gateway's settings document and its fields, for Moderators."""
	frappe.only_for(MODERATOR_ROLES)
	gateway = frappe.get_doc("Payment Gateway", payment_gateway)

	if gateway.gateway_controller is None:
		try:
			data = frappe.get_doc(f"{payment_gateway} Settings").as_dict()
			meta = frappe.get_meta(f"{payment_gateway} Settings").fields
			doctype = f"{payment_gateway} Settings"
			docname = f"{payment_gateway} Settings"
		except Exception:
			frappe.throw(_("{0} Settings not found").format(payment_gateway))
	else:
		try:
			data = frappe.get_doc(gateway.gateway_settings, gateway.gateway_controller).as_dict()
			meta = frappe.get_meta(gateway.gateway_settings).fields
			doctype = gateway.gateway_settings
			docname = gateway.gateway_controller
		except Exception:
			frappe.throw(_("{0} Settings not found").format(payment_gateway))

	gateway_fields = get_transformed_fields(meta, data)

	return {
		"fields": gateway_fields,
		"data": data,
		"doctype": doctype,
		"docname": docname,
	}


def get_transformed_fields(meta: list, data: dict = None):
	transformed_fields = []
	for row in meta:
		if row.fieldtype not in ["Column Break", "Section Break"]:
			if row.fieldtype in ["Attach", "Attach Image"]:
				fieldtype = "Upload"
				if data and data.get(row.fieldname):
					data[row.fieldname] = get_file_info(data.get(row.fieldname))
			elif row.fieldtype == "Check":
				fieldtype = "checkbox"
			else:
				fieldtype = row.fieldtype

			field = {
				"label": row.label,
				"name": row.fieldname,
				"type": fieldtype,
			}

			if row.reqd:
				field["reqd"] = 1

			if row.options:
				field["options"] = row.options

			if row.default:
				field["default"] = row.default

			if row.description:
				field["description"] = row.description

			transformed_fields.append(field)

	return transformed_fields


@frappe.whitelist(methods=["GET"])
def get_new_gateway_fields(doctype: str) -> list[dict]:
	"""The fields of a `<Provider> Settings` doctype, for a Moderator adding that gateway."""
	frappe.only_for(MODERATOR_ROLES)
	if not doctype.endswith(" Settings"):
		frappe.throw(_("Only a payment provider's settings can be set up here."), frappe.PermissionError)
	try:
		meta = frappe.get_meta(doctype).fields
	except Exception:
		frappe.throw(_("{0} not found").format(doctype))

	transformed_fields = get_transformed_fields(meta)

	return transformed_fields
