# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.roles import MODERATOR_ROLES


class LMSCategory(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		category: DF.Data
	# end: auto-generated types

	pass


@frappe.whitelist(methods=["POST"])
def delete_category(category: str) -> dict:
	"""Unlink a category from every course and batch, then delete it.

	LMS Course.category and LMS Batch.category are Link fields, so Frappe
	refuses to delete a category that is still in use. Clearing the references
	first keeps the two steps in one transaction.
	"""
	frappe.only_for(MODERATOR_ROLES)

	if not category or not isinstance(category, str):
		frappe.throw(_("Category is required."))

	if not frappe.db.exists("LMS Category", category):
		frappe.throw(_("Category {0} does not exist.").format(category))

	unlinked = {}
	for doctype in ("LMS Course", "LMS Batch"):
		names = frappe.get_all(doctype, filters={"category": category}, pluck="name")
		for name in names:
			frappe.db.set_value(doctype, name, "category", None)
		unlinked[doctype] = len(names)

	frappe.delete_doc("LMS Category", category)
	return unlinked
