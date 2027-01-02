# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from pypika.terms import LiteralValue

from lms.lms.permissions import (
	authored_batch_condition,
	can_author_batch,
	is_site_administrator,
	validate_filed_for_self,
)
from lms.lms.utils import has_moderator_role


class LMSBatchFeedback(Document):
	def validate(self):
		validate_filed_for_self(self, "member")
		self.validate_member_is_enrolled()

	def validate_member_is_enrolled(self):
		if not frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch, "member": self.member}):
			frappe.throw(
				_("{0} is not enrolled in batch {1}, so cannot give feedback on it.").format(
					frappe.bold(self.member), frappe.bold(self.batch)
				),
				frappe.PermissionError,
				title=_("Not enrolled in batch"),
			)


def has_permission(doc, ptype="read", user=None):
	"""The staff DocPerm rows narrowed to reading the feedback on their batches: what learners
	wrote is not theirs to change. A saved row is judged by its stored batch and member too."""
	user = user or frappe.session.user
	if is_site_administrator(user) or has_moderator_role(user):
		return True
	rows = [doc]
	if not doc.is_new():
		stored = frappe.db.get_value(doc.doctype, doc.name, ["batch", "member"], as_dict=True)
		if not stored:
			return False
		rows.append(stored)
	if all(row.member == user for row in rows) or (doc.is_new() and not doc.member):
		return True
	return ptype in ("read", "select", "print", "report", "export", None) and all(
		can_author_batch(row.batch, user=user) for row in rows
	)


def get_permission_query_conditions(user=None):
	"""List-read counterpart of :func:`has_permission`, as SQL."""
	user = user or frappe.session.user
	if is_site_administrator(user) or has_moderator_role(user):
		return ""
	feedback = frappe.qb.DocType("LMS Batch Feedback")
	own = feedback.member == LiteralValue(frappe.db.escape(user))
	condition = Bracket(own | authored_batch_condition(feedback.batch, user))
	return condition.get_sql(with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"')
