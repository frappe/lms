"""The payment gateway settings form."""

from collections.abc import Iterable

import frappe
from frappe import _
from frappe.utils import cint

from lms.lms.branding import get_file_info
from lms.lms.roles import MODERATOR_ROLES, STAFF_ROLES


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


# A search_link query, which Frappe calls by its dotted path.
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

	settings = gateway.gateway_settings or f"{payment_gateway} Settings"
	# The settings hold the provider's secrets, so whoever may not read them there may not here.
	frappe.has_permission(settings, "read", throw=True)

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


def get_transformed_fields(meta: list, data: dict = None) -> list:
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


def get_field_meta(doctype: str, fieldnames: Iterable[str]) -> dict[str, dict]:
	"""Returns field metadata for 'fieldnames' from 'doctype'"""
	meta = frappe.get_meta(doctype)
	fieldnames_meta = {}

	for fieldname in fieldnames:
		field = meta.get_field(fieldname)
		if field:
			fieldnames_meta[fieldname] = {
				"reqd": field.reqd,
				"default": field.default,
				"description": field.description,
			}

	return fieldnames_meta
