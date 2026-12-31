# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt


import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_email_address, rounded
from frappe.utils.caching import request_cache

from lms.lms.roles import Member

FIXED = "Fixed"
COUNTRY_TTL = 24 * 60 * 60
FAILED_COUNTRY_TTL = 10 * 60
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
	item = frappe._dict(name=name, amount=amount, currency=currency, enabled=enabled)
	return get_prices(doctype, [item], country)[name]


def get_prices(doctype: str, items: list[frappe._dict], country: str | None = None) -> dict[str, tuple]:
	"""get_price of each item (name, amount, currency, enabled) with one country lookup
	and one query for the lot."""
	prices = {item.name: (item.amount, item.currency) for item in items}
	enabled = [item for item in items if item.enabled]
	if not enabled:
		return prices
	country = get_billing_country(country)
	# The billing country is declared by the buyer, so a lower price also needs their IP there.
	if country != get_country_code():
		return prices
	rows = {
		row.parent: row
		for row in frappe.get_all(
			"LMS Price",
			{
				"parenttype": doctype,
				"parent": ["in", [item.name for item in enabled]],
				"country": country or "",
			},
			["parent", *PRICE_FIELDS],
		)
	}
	for item in enabled:
		if row := rows.get(item.name):
			prices[item.name] = get_discounted_price(row, item.amount, item.currency)
	return prices


def get_discounted_price(row: frappe._dict, amount: float, currency: str) -> tuple:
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


def own_address() -> dict[str, str]:
	"""Filters for the caller's billing addresses. Anyone may save an Address with another user's
	email, and its owner goes on reading what is billed to it."""
	return {"email_id": get_email_address(), "owner": frappe.session.user}


def get_billing_country(country: str | None = None) -> str | None:
	"""The country a price and its tax are both worked out for: the one given, else
	the buyer's latest billing address, else their profile, else their location."""
	if country:
		return country

	address_country = frappe.get_all(
		"Address",
		filters=own_address(),
		pluck="country",
		order_by="creation desc",
		limit=1,
	)
	return (
		(address_country[0] if address_country else None)
		or frappe.db.get_value("User", frappe.session.user, "country")
		or get_country_code()
	)


# Not memoize_for_request: that drops its answers on a write, which would repeat this HTTP call.
@request_cache
def get_country_code() -> str | None:
	ip = getattr(frappe.local, "request_ip", None)
	# Jobs, the console and tests have no visitor to locate.
	if not ip:
		return None

	key = f"lms:visitor-country:{ip}"
	cached = frappe.cache.get_value(key, expires=True)
	if cached is None:
		country, seconds = locate_ip(ip)
		cached = country or ""
		frappe.cache.set_value(key, cached, expires_in_sec=seconds)
	return cached or None


def locate_ip(ip: str) -> tuple[str | None, int]:
	"""The country of `ip`, and for how many seconds that answer holds: a failed lookup is
	tried again sooner."""
	try:
		res = requests.get(
			f"http://ip-api.com/json/{ip}",
			timeout=3,
		)
		data = res.json()
		if data.get("status") != "fail":
			return frappe.db.get_value("Country", {"code": data.get("countryCode")}, "name"), COUNTRY_TTL
	except Exception:
		# A buyer whose country is unknown pays the regular price, so say why.
		frappe.log_error(title="Could not find the visitor's country", defer_insert=True)
	return None, FAILED_COUNTRY_TTL
