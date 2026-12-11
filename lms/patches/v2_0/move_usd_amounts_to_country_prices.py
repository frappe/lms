from functools import cache

import frappe
import requests
from frappe.query_builder.functions import IfNull
from frappe.utils import cint, flt, rounded
from pypika.terms import Criterion

PRICE_FIELD = {"LMS Course": "course_price", "LMS Batch": "amount"}
PAID_FIELDS = {"LMS Course": ("paid_course", "paid_certificate"), "LMS Batch": ("paid_batch",)}


def execute() -> None:
	"""While "Show USD equivalent" was on, buyers in the Payment Countries paid the
	local price and everyone else the USD amount. So the USD amount becomes the regular
	price and the local price the subsidized price for those countries."""
	# Read from Singles: the field is gone from LMS Settings, so get_single_value refuses it.
	if cint(
		frappe.db.get_value(
			"Singles", {"doctype": "LMS Settings", "field": "show_usd_equivalent"}, "value", order_by=None
		)
	):
		# Read as a table: the Payment Country doctype is gone from the code.
		countries = []
		if frappe.db.table_exists("Payment Country"):
			table = frappe.qb.DocType("Payment Country")
			countries = (
				frappe.qb.from_(table)
				.select(table.country)
				.where(table.parenttype == "LMS Settings")
				.orderby(table.idx)
			).run(pluck=True)
		apply_rounding = cint(
			frappe.db.get_value(
				"Singles", {"doctype": "LMS Settings", "field": "apply_rounding"}, "value", order_by=None
			)
		)
		moved = {}
		for doctype in PRICE_FIELD:
			moved.update(move_usd_amounts(doctype, countries, apply_rounding))
		set_fixed_coupon_currencies(moved)

	frappe.db.delete(
		"Singles",
		{"doctype": "LMS Settings", "field": ["in", ["show_usd_equivalent", "apply_rounding"]]},
	)


def move_usd_amounts(doctype: str, countries: list[str], apply_rounding: int) -> dict[tuple[str, str], str]:
	"""Returns the old local currency of each moved item. A paid course, certificate or batch
	without a USD amount was charged its price converted at the day's rate, so it gets that."""
	price_field = PRICE_FIELD[doctype]
	table = frappe.qb.DocType(doctype)
	fields = [table.name, table[price_field].as_("price"), table.currency]
	to_move = Criterion.any([table[field] == 1 for field in PAID_FIELDS[doctype]]) & (table[price_field] > 0)
	if frappe.db.has_column(doctype, "amount_usd"):
		fields.append(table.amount_usd)
		to_move |= table.amount_usd > 0
	priced = (frappe.qb.from_(table).select(*fields).where(to_move & (table.currency != "USD"))).run(
		as_dict=True
	)
	moved = {}
	for row in priced:
		row.amount_usd = flt(row.get("amount_usd")) or usd_equivalent(row.price, row.currency, apply_rounding)
		if not row.amount_usd:
			# No rate (checkout couldn't convert it either), or the price rounds to 0 USD.
			frappe.log_error(
				title="USD equivalent migration: no USD price",
				message=f"{doctype} {row.name} keeps its {row.currency} price: it has no USD equivalent "
				f"(no {row.currency} to USD rate, or it converts to less than 1 USD). Set its price in "
				"USD if it should be sold outside the Payment Countries.",
			)
			continue
		taken = set(frappe.get_all("LMS Price", {"parenttype": doctype, "parent": row.name}, pluck="country"))
		# A subsidized price of 0 fails LMS Price validation, so an item without a local price gets none.
		subsidized = [
			country for country in dict.fromkeys(countries) if country not in taken and flt(row.price) > 0
		]
		for idx, country in enumerate(subsidized, start=len(taken) + 1):
			frappe.get_doc(
				{
					"doctype": "LMS Price",
					"parenttype": doctype,
					"parent": row.name,
					"parentfield": "prices",
					"idx": idx,
					"country": country,
					"price_type": "Fixed",
					"amount": row.price,
					"currency": row.currency,
				}
			).db_insert()
		# Done last, so a re-run finds the row in USD and skips it.
		frappe.db.set_value(
			doctype,
			row.name,
			{
				price_field: row.amount_usd,
				"currency": "USD",
				"enable_country_prices": cint(bool(subsidized or taken)),
			},
			update_modified=False,
		)
		moved[(doctype, row.name)] = row.currency
	return moved


@cache
def exchange_rate(currency: str) -> float:
	"""The rate the USD equivalent used, from the same source; 0 when it has no rate for the currency.
	Raises when the service can't be reached, so the migration stops before the settings it needs
	are deleted and can be run again."""
	try:
		response = requests.get(f"https://api.frankfurter.app/latest?from={currency}&to=USD", timeout=10)
	except requests.RequestException as error:
		raise frappe.ValidationError(
			f"Couldn't reach api.frankfurter.app for the {currency} to USD rate, needed to move "
			"USD-equivalent prices. Check the network and run the migration again."
		) from error
	if response.status_code == 404:
		return 0
	response.raise_for_status()
	return flt(response.json()["rates"]["USD"])


def usd_equivalent(amount: float, currency: str, apply_rounding: int) -> float:
	"""The USD price "Show USD equivalent" charged, rounded up to the next 100 when "Apply rounding" was on."""
	usd = flt(flt(amount) * exchange_rate(currency), 2)
	if apply_rounding and usd % 100:
		usd = usd + 100 - usd % 100
	return rounded(usd)


def set_fixed_coupon_currencies(moved: dict[tuple[str, str], str]) -> None:
	"""A fixed amount was in the item's old local currency, which only the subsidized price keeps.
	A coupon whose items were in different currencies is left blank."""
	if not moved:
		return
	coupon = frappe.qb.DocType("LMS Coupon")
	item = frappe.qb.DocType("LMS Coupon Item")
	rows = (
		frappe.qb.from_(item)
		.join(coupon)
		.on(item.parent == coupon.name)
		.select(coupon.name, item.reference_doctype, item.reference_name)
		.where(
			(item.parenttype == "LMS Coupon")
			& (coupon.discount_type == "Fixed Amount")
			& (IfNull(coupon.currency, "") == "")
		)
	).run(as_dict=True)
	currencies = {}
	for row in rows:
		key = (row.reference_doctype, row.reference_name)
		old_currency = moved.get(key) or frappe.db.get_value(*key, "currency")
		currencies.setdefault(row.name, set()).add(old_currency)
	moved_coupons = {row.name for row in rows if (row.reference_doctype, row.reference_name) in moved}
	for name in moved_coupons:
		if len(currencies[name]) == 1:
			frappe.db.set_value("LMS Coupon", name, "currency", currencies[name].pop(), update_modified=False)
