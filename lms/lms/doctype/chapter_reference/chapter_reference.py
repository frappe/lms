# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from lms.lms.access.course import refuse_foreign_outline_rows


class ChapterReference(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		chapter: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types

	def validate(self) -> None:
		# Only a row saved on its own; LMSCourse.validate checks the rows it saves.
		refuse_foreign_outline_rows(self.parent, "Course Chapter", [self.chapter])
