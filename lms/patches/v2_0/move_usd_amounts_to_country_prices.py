import frappe
from frappe.geo.country_info import get_all as get_country_info
from frappe.utils import cint


def execute():
	"""While "Show USD equivalent" was on, buyers outside the primary countries paid a
	course's or batch's USD amount. Those in a USD country keep it as a subsidized price."""
	# Read from Singles: the field is gone from LMS Settings, so get_single_value refuses it.
	if cint(
		frappe.db.get_value(
			"Singles", {"doctype": "LMS Settings", "field": "show_usd_equivalent"}, "value", order_by=None
		)
	):
		for doctype in ("LMS Course", "LMS Batch"):
			if frappe.db.has_column(doctype, "amount_usd"):
				move_usd_amounts(doctype)

	frappe.db.delete(
		"Singles",
		{"doctype": "LMS Settings", "field": ["in", ["show_usd_equivalent", "apply_rounding"]]},
	)


def move_usd_amounts(doctype: str) -> None:
	excluded = set(frappe.get_all("Payment Country", {"parenttype": "LMS Settings"}, pluck="country"))
	countries = [
		name
		for name, info in get_country_info().items()
		if info.get("currency") == "USD" and name not in excluded and frappe.db.exists("Country", name)
	]
	table = frappe.qb.DocType(doctype)
	priced = (
		frappe.qb.from_(table)
		.select(table.name, table.amount_usd)
		.where((table.amount_usd > 0) & (table.currency != "USD"))
	).run(as_dict=True)
	for row in priced:
		taken = set(frappe.get_all("LMS Price", {"parenttype": doctype, "parent": row.name}, pluck="country"))
		for idx, country in enumerate(sorted(set(countries) - taken), start=len(taken) + 1):
			frappe.get_doc(
				{
					"doctype": "LMS Price",
					"parenttype": doctype,
					"parent": row.name,
					"parentfield": "prices",
					"idx": idx,
					"country": country,
					"price_type": "Fixed",
					"amount": row.amount_usd,
					"currency": "USD",
				}
			).db_insert()
		frappe.db.set_value(doctype, row.name, "enable_country_prices", 1, update_modified=False)
