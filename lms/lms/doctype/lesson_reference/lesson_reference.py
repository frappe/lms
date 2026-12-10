# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from lms.lms.lessons.outline import update_lesson_count


class LessonReference(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		lesson: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types

	def after_insert(self) -> None:
		# Only a row inserted on its own: a chapter save writes its rows without this hook.
		update_lesson_count(frappe.db.get_value("Course Chapter", self.parent, "course"))
