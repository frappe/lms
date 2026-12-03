# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from lms.lms.permissions import (
	authored_batch_condition,
	can_author_batch,
	can_read_all_live_class_attendance,
)


class LMSLiveClassParticipant(Document):
	pass


def has_permission(doc, ptype="read", user=None):
	"""Anyone else reads the attendance of classes in batches they author, and changes none.
	ptype None is Frappe's full permission map; DocPerm still limits it to read."""
	user = user or frappe.session.user
	if can_read_all_live_class_attendance(user):
		return True
	if ptype not in ("read", "select", None):
		return False
	return can_author_batch(frappe.db.get_value("LMS Live Class", doc.live_class, "batch_name"), user=user)


def get_permission_query_conditions(user=None):
	"""List-read counterpart of has_permission."""
	user = user or frappe.session.user
	if can_read_all_live_class_attendance(user):
		return ""
	live_class = frappe.qb.DocType("LMS Live Class")
	participant = frappe.qb.DocType("LMS Live Class Participant")
	classes = (
		frappe.qb.from_(live_class)
		.select(live_class.name)
		.where(authored_batch_condition(live_class.batch_name, user))
	)
	return participant.live_class.isin(classes).get_sql(
		with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"'
	)
