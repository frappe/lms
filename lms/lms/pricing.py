# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, rounded

if TYPE_CHECKING:
	from lms.lms.doctype.lms_batch.lms_batch import LMSBatch
	from lms.lms.doctype.lms_course.lms_course import LMSCourse


FIXED = "Fixed"
PRICE_FIELDS = ["country", "price_type", "amount", "currency", "percent_off"]


def get_primary_currency() -> str:
	"""The currency new courses and batches are priced in."""
	return frappe.db.get_single_value("LMS Settings", "default_currency") or "USD"


def get_price(
	doctype: str, name: str, amount: float, currency: str, enabled: bool, country: str | None = None
) -> tuple:
	"""What a buyer billed in `country` pays: their country's subsidized price when
	the switch is on and their IP is in that country too, else the regular price.
	`country` defaults to the session user's billing country."""
	from lms.lms.utils import get_billing_country, get_country_code

	if not enabled:
		return amount, currency
	country = get_billing_country(country)
	row = frappe.db.get_value(
		"LMS Price",
		{"parenttype": doctype, "parent": name, "country": country or ""},
		PRICE_FIELDS,
		as_dict=True,
	)
	# The billing country is declared by the buyer, so a lower price also needs their IP there.
	if not row or country != get_country_code():
		return amount, currency
	if row.price_type == FIXED:
		return flt(row.amount), row.currency or currency
	return get_percent_price(amount, row.percent_off), currency


def get_percent_price(amount: float, percent_off: float) -> float:
	"""Whole units, rounded half up as the Settings preview does, so the charge matches what was shown.
	Never above the regular price, which rounding up could pass."""
	price = rounded(flt(amount) * (100 - flt(percent_off)) / 100, 0, "Commercial Rounding")
	return min(price, flt(amount))


def validate_prices(doc: Document, amount: float, currency: str | None) -> None:
	"""One row per country, each with a usable value below the regular price."""
	seen = set()
	for row in doc.get("prices") or []:
		if row.country in seen:
			frappe.throw(_("Row {0}: {1} has more than one price.").format(row.idx, row.country))
		seen.add(row.country)
		if row.price_type == FIXED:
			row.percent_off = 0
			row.currency = row.currency or currency
			if flt(row.amount) <= 0:
				frappe.throw(
					_("Row {0}: the price for {1} must be more than zero.").format(row.idx, row.country)
				)
			if row.currency == currency and flt(amount) and flt(row.amount) >= flt(amount):
				frappe.throw(
					_("Row {0}: the price for {1} must be below the regular price.").format(
						row.idx, row.country
					)
				)
		else:
			row.amount = 0
			row.currency = None
			if not 0 <= flt(row.percent_off) < 100:
				frappe.throw(_("Row {0}: the percent off must be from 0 to less than 100.").format(row.idx))
			# A charge of zero would skip the payment gateway and grant access for free.
			if flt(amount) > 0 and get_percent_price(amount, row.percent_off) <= 0:
				frappe.throw(
					_("Row {0}: the price for {1} rounds to zero. Lower the percent off.").format(
						row.idx, row.country
					)
				)


# What only a Moderator sets, besides the `prices` table: publishing and the sale price.
MODERATOR_FIELDS = {
	"LMS Course": (
		"published",
		"paid_course",
		"paid_certificate",
		"course_price",
		"currency",
		"enable_country_prices",
	),
	"LMS Batch": ("published", "paid_batch", "amount", "currency", "enable_country_prices"),
}


def check_moderator_fields(doc: Document) -> None:
	"""Only a Moderator publishes or prices a course or batch, however the save arrives.
	A new record may not start published or priced; currency only counts once stored,
	since a new record gets the primary one."""
	from lms.lms.roles import Member

	if Member().is_moderator:
		return
	stored = None if doc.is_new() else doc.get_doc_before_save()
	# The certificate is what a paid certificate sells, so switching it changes the sale.
	if stored and stored.get("paid_certificate") and is_changed(doc, stored, "enable_certification"):
		frappe.throw(_("Only a Moderator can turn a paid certificate on or off."), frappe.PermissionError)
	changed = [field for field in MODERATOR_FIELDS[doc.doctype] if is_changed(doc, stored, field)]
	if price_rows(doc) != price_rows(stored):
		changed.append("prices")
	if changed:
		frappe.throw(
			_("Only a Moderator can publish or set the price of a {0}: {1}.").format(
				_(doc.doctype), ", ".join(_(doc.meta.get_label(field)) for field in changed)
			),
			frappe.PermissionError,
		)


def is_changed(doc: Document, stored: Document | None, field: str) -> bool:
	if stored is None:
		return field != "currency" and bool(doc.get(field))
	if doc.meta.get_field(field).fieldtype in ("Check", "Currency", "Float", "Int"):
		return flt(doc.get(field)) != flt(stored.get(field))
	return (doc.get(field) or None) != (stored.get(field) or None)


def price_rows(doc: Document | None) -> list[tuple]:
	if not doc:
		return []
	return [tuple(row.get(field) for field in PRICE_FIELDS) for row in doc.get("prices") or []]
