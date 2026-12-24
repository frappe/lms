# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class LMSVideoTranscript(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		error: DF.SmallText | None
		fetched_on: DF.Datetime | None
		is_generated: DF.Check
		language: DF.Data | None
		method: DF.Literal["", "Captions", "Speech"]
		provider: DF.Literal["youtube", "vimeo", "cloudflare", "bunny", "file"]
		source: DF.Data | None
		source_language: DF.Data | None
		status: DF.Literal["Ready", "Unavailable"]
		text: DF.LongText | None
		video_id: DF.Data
	# end: auto-generated types
