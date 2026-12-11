# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, nowdate
from pypika import Case
from pypika import functions as fn

from lms.lms.access.batch import taught_by
from lms.lms.access.course import render_condition
from lms.lms.roles import Member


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


COUPON_TARGET_DOCTYPES = ("LMS Course", "LMS Batch")


def _unrestricted_coupon_access(user: str) -> bool:
	return Member(user).is_moderator


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""A coupon belongs to whoever authors every course/batch its items name."""
	user = user or frappe.session.user
	if _unrestricted_coupon_access(user):
		return True

	incoming = doc.get("applicable_items") or []
	if doc.is_new():
		# reference_name is reqd; a half-filled row defers to _validate_mandatory.
		incoming = [item for item in incoming if item.get("reference_name")]

	targets = {(item.get("reference_doctype"), item.get("reference_name")) for item in incoming}
	targets |= _stored_coupon_targets(doc)
	if not targets:
		# A saved coupon naming nothing is unresolvable; a new one defers to validate().
		return doc.is_new()

	denied = targets - _authored_coupon_targets(targets, user)
	if denied:
		frappe.logger("lms.security").warning(
			"Coupon denied: user=%s coupon=%s targets=%s ptype=%s", user, doc.name, list(denied), ptype
		)
		return False

	return True


def _stored_coupon_targets(doc: Document) -> set:
	"""The coupon's rows as the database holds them, not the caller's in-memory ones --
	or a write could repoint someone else's coupon at the caller's own course."""
	if doc.is_new():
		return set()

	rows = frappe.get_all(
		"LMS Coupon Item",
		filters={"parent": doc.name, "parenttype": "LMS Coupon"},
		fields=["reference_doctype", "reference_name"],
	)
	return {(row.reference_doctype, row.reference_name) for row in rows}


def _authored_coupon_targets(targets: set, user: str) -> set:
	authored = set()
	for doctype in COUPON_TARGET_DOCTYPES:
		names = [name for target_doctype, name in targets if target_doctype == doctype and name]
		if names:
			target = frappe.qb.DocType(doctype)
			rows = taught_by(doctype, user).where(target.name.isin(names)).run(pluck=True)
			authored.update((doctype, name) for name in rows)
	return authored


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`, as SQL. A coupon with
	no items forms no group and is not listed -- the same fail-closed answer as above."""
	user = user or frappe.session.user
	if _unrestricted_coupon_access(user):
		return ""

	item = frappe.qb.DocType("LMS Coupon Item")
	is_authored = (
		Case()
		.when(
			(item.reference_doctype == "LMS Course")
			& item.reference_name.isin(taught_by("LMS Course", user)),
			1,
		)
		.when(
			(item.reference_doctype == "LMS Batch") & item.reference_name.isin(taught_by("LMS Batch", user)),
			1,
		)
		.else_(0)
	)
	authored_coupons = (
		frappe.qb.from_(item)
		.where(item.parenttype == "LMS Coupon")
		.groupby(item.parent)
		.having(fn.Count(item.name) == fn.Sum(is_authored))
		.select(item.parent)
	)
	coupon = frappe.qb.DocType("LMS Coupon")
	return render_condition(coupon.name.isin(authored_coupons))
