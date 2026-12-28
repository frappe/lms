# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import cint

from lms.lms.learner_methods import allow_learners


class LMSSource(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		source: DF.Data | None
	# end: auto-generated types

	pass


MAX_SEARCH_RESULTS = 20


# email-ids: learners may search through Frappe's own link query once they hold a DocPerm here.
# Frappe's LMS Source link search calls this through the standard_queries hook.
@allow_learners
@frappe.whitelist(methods=["GET", "POST"])
def search_sources(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> list:
	"""Link search on LMS Source, which learners pick at checkout but hold no DocPerm on."""
	return frappe.get_all(
		"LMS Source",
		filters={"name": ["like", f"%{txt}%"]},
		start=max(cint(start), 0),
		# 0 would list every source.
		page_length=min(max(cint(page_len), 1), MAX_SEARCH_RESULTS),
		order_by="name",
		as_list=True,
	)
