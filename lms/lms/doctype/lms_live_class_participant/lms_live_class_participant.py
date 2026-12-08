# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from lms.lms.access.batch import authored_batch_condition, can_author_batch
from lms.lms.access.course import render_condition
from lms.lms.roles import Member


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


def has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
	"""Staff DocPerm rows narrowed to reading the attendance of batches the user is staff of.
	ptype None is Frappe's full permission map; DocPerm still limits it to read."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True
	if ptype not in ("read", "select", None):
		return False
	batch = frappe.db.get_value("LMS Live Class", doc.get("live_class"), "batch_name")
	return can_author_batch(batch, user=user)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`, as SQL."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""
	participant = frappe.qb.DocType("LMS Live Class Participant")
	live_class = frappe.qb.DocType("LMS Live Class")
	authored = (
		frappe.qb.from_(live_class)
		.select(live_class.name)
		.where(authored_batch_condition(live_class.batch_name, user))
	)
	return render_condition(participant.live_class.isin(authored))
