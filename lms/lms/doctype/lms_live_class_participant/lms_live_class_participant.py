# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from lms.lms.access.batch import (
	authored_batch_condition,
	can_author_batch,
	can_read_all_live_class_attendance,
)
from lms.lms.access.course import render_condition


class LMSLiveClassParticipant(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		duration: DF.Int
		joined_at: DF.Datetime
		left_at: DF.Datetime
		live_class: DF.Link
		member: DF.Link
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
		member_username: DF.Data | None
	# end: auto-generated types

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
	return render_condition(participant.live_class.isin(classes))
