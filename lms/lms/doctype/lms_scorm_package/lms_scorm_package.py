# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from pypika.terms import LiteralValue

from lms.lms.access.batch import taught_by
from lms.lms.access.course import can_author_course, render_condition
from lms.lms.roles import Member
from lms.lms.scorm.storage import new_package_id


class LMSSCORMPackage(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		course: DF.Link
		data_from_lms: DF.SmallText | None
		error: DF.SmallText | None
		expanded_bytes: DF.Int
		file_count: DF.Int
		launch_path: DF.SmallText | None
		legacy_path: DF.Data | None
		manifest_path: DF.SmallText | None
		mastery_score: DF.Float
		package_file: DF.Link | None
		replaced_by: DF.Link | None
		scorm_version: DF.Literal["", "1.2", "2004", "Unknown"]
		sha256: DF.Data | None
		status: DF.Literal["Processing", "Ready", "Failed", "Missing", "Superseded"]
	# end: auto-generated types

	def autoname(self):
		self.name = new_package_id()


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""Moderators and the authors of the package's course; learners only ever get a play URL."""
	return bool(doc.get("course")) and can_author_course(doc.course, user=user)


def get_permission_query_conditions(user: str | None = None) -> str:
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""
	package = frappe.qb.DocType("LMS SCORM Package")
	course = frappe.qb.DocType("LMS Course")
	owned = (
		frappe.qb.from_(course)
		.select(course.name)
		.where(course.owner == LiteralValue(frappe.db.escape(user)))
	)
	return render_condition(package.course.isin(taught_by("LMS Course", user)) | package.course.isin(owned))
