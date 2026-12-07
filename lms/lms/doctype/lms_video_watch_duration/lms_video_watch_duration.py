# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from lms.lms.access.course import course_record_has_permission, course_record_query_conditions


class LMSVideoWatchDuration(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		chapter: DF.Link | None
		course: DF.Link | None
		lesson: DF.Link
		member: DF.Link
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
		member_username: DF.Data | None
		source: DF.Data
		watch_time: DF.Data
	# end: auto-generated types

	pass


def on_doctype_update():
	# Backs the (member, lesson, source) lookup in track_video_watch_duration.
	# Runs on every doctype sync (fresh install + re-sync), so new sites get the
	# index that the one-time patch only adds to existing sites. Idempotent.
	frappe.db.add_index("LMS Video Watch Duration", ["member", "lesson", "source"])


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return course_record_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return course_record_query_conditions(user, "LMS Video Watch Duration")
