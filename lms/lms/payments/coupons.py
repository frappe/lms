"""Coupon discounts and GST."""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from lms.lms.pricing import get_country_code

GST_RATE = 0.18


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
