# Copyright (c) 2026, FOSS United and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class LMSQuizViolationLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		event_type: DF.Literal["tab_switch", "no_face", "multiple_faces", "focus_loss", "camera_disconnect"]
		quiz_submission: DF.Link
		severity: DF.Literal["violation", "warning"]
		timestamp: DF.Datetime | None
	# end: auto-generated types

	pass
