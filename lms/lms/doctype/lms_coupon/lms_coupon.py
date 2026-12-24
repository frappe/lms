# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, nowdate


class LMSCoupon(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_coupon_item.lms_coupon_item import LMSCouponItem

		applicable_items: DF.Table[LMSCouponItem]
		code: DF.Data
		currency: DF.Link | None
		discount_type: DF.Literal["Percentage", "Fixed Amount"]
		enabled: DF.Check
		expires_on: DF.Date | None
		fixed_amount_discount: DF.Currency
		percentage_discount: DF.Percent
		redemption_count: DF.Int
		usage_limit: DF.Int
	# end: auto-generated types

	def validate(self) -> None:
		self.convert_to_uppercase()
		self.validate_expiry_date()
		self.validate_applicable_items()
		self.validate_usage_limit()
		self.validate_discount()

	def convert_to_uppercase(self) -> None:
		if self.code:
			self.code = self.code.strip().upper()

	def validate_expiry_date(self) -> None:
		if not self.enabled:
			return

		if self.expires_on and str(self.expires_on) < nowdate():
			frappe.throw(_("Expiry date cannot be in the past"))

	def validate_applicable_items(self) -> None:
		if not self.get("applicable_items") or len(self.get("applicable_items")) == 0:
			frappe.throw(_("At least one applicable item is required"))

	def validate_usage_limit(self) -> None:
		if self.usage_limit is not None and cint(self.usage_limit) < 0:
			frappe.throw(_("Usage limit cannot be negative"))

	def validate_discount(self) -> None:
		if self.discount_type == "Percentage" and not 0 < flt(self.percentage_discount) <= 100:
			frappe.throw(_("The percentage discount must be more than 0, up to 100."))
		if self.discount_type == "Fixed Amount" and flt(self.fixed_amount_discount) <= 0:
			frappe.throw(_("The fixed discount must be more than zero."))
