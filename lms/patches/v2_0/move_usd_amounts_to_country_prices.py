import frappe
from frappe.utils import cint

PRICE_FIELD = {"LMS Course": "course_price", "LMS Batch": "amount"}


def execute():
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
		for doctype in PRICE_FIELD:
			if frappe.db.has_column(doctype, "amount_usd"):
				move_usd_amounts(doctype, countries)

	frappe.db.delete(
		"Singles",
		{"doctype": "LMS Settings", "field": ["in", ["show_usd_equivalent", "apply_rounding"]]},
	)


def move_usd_amounts(doctype: str, countries: list[str]) -> None:
	price_field = PRICE_FIELD[doctype]
	table = frappe.qb.DocType(doctype)
	priced = (
		frappe.qb.from_(table)
		.select(table.name, table[price_field].as_("price"), table.currency, table.amount_usd)
		.where((table.amount_usd > 0) & (table.currency != "USD"))
	).run(as_dict=True)
	for row in priced:
		taken = set(frappe.get_all("LMS Price", {"parenttype": doctype, "parent": row.name}, pluck="country"))
		subsidized = [country for country in dict.fromkeys(countries) if country not in taken]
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
				"enable_country_prices": cint(bool(countries or taken)),
			},
			update_modified=False,
		)
