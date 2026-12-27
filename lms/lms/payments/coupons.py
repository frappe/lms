"""Coupon discounts and GST."""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, getdate

from lms.lms.locking import locked_get_all
from lms.lms.pricing import get_country_code

GST_RATE = 0.18
# How long a started checkout keeps its coupon from other orders.
HOLD_SECONDS = 60 * 60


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


def hold_coupon(coupon: str, order: dict) -> bool:
	"""Refuse an order that would discount more purchases than the coupon's usage limit, counting
	the unpaid orders of the last hour. The caller's unpaid orders for this same item are the
	ones this order replaces, so they do not count. Returns whether the coupon is now locked:
	one without a limit is not, so its buyers never wait for each other.

	Called before the order locks a payment row, so the coupon's lock puts its orders in line. A
	callback locks a payment and then the coupon, so a row it holds is not waited for: that
	order is being paid, and counts."""
	if not cint(frappe.db.get_value("LMS Coupon", coupon, "usage_limit")):
		return False
	stored = frappe.db.get_value(
		"LMS Coupon", coupon, ["usage_limit", "redemption_count"], as_dict=True, for_update=True
	)
	if not stored or not cint(stored.usage_limit):
		return True
	item_fields = ("payment_for_document_type", "payment_for_document", "payment_for_certificate")
	fields = ["name", "member", "modified", "payment_received", *item_fields]
	orders = locked_get_all("LMS Payment", {"coupon": coupon}, fields, skip_locked=True)
	being_paid = frappe.get_all(
		"LMS Payment",
		{"coupon": coupon, "payment_received": 0, "name": ("not in", [row.name for row in orders])},
		pluck="name",
	)
	oldest = add_to_date(None, seconds=-HOLD_SECONDS, as_datetime=True)
	unpaid = [row for row in orders if not row.payment_received and row.modified > oldest]
	others = [row for row in unpaid if row.member != order["member"]]
	own = [
		row
		for row in unpaid
		if row.member == order["member"] and any(row[field] != order[field] for field in item_fields)
	]
	left = cint(stored.usage_limit) - cint(stored.redemption_count) - len(being_paid + others + own)
	if left > 0:
		return True
	if own:
		frappe.throw(
			_("You already used this coupon on another order. Pay for that order, or try again in an hour.")
		)
	frappe.throw(_("This coupon is being used in another purchase. Try again in an hour."))


def calculate_discount_amount(base_amount: float, coupon: dict) -> float:
	discount = 0
	if coupon.discount_type == "Percentage":
		discount = flt(base_amount) * flt(coupon.percentage_discount) / 100
	elif coupon.discount_type == "Fixed Amount":
		discount = coupon.fixed_amount_discount
	return max(min(flt(discount), flt(base_amount)), 0)
