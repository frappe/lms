# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.roles import Member


class LMSGoogleMeetSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		account_name: DF.Data
		enabled: DF.Check
		google_calendar: DF.Link
		member: DF.Link
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
	# end: auto-generated types

	def validate(self) -> None:
		self.validate_member()
		self.validate_calendar_owner()

	def validate_member(self) -> None:
		"""Staff file accounts for themselves; a Moderator for anyone."""
		if (
			self.has_value_changed("member")
			and self.member != frappe.session.user
			and not Member().is_moderator
		):
			frappe.throw(_("You can only add a Google Meet account for yourself."), frappe.PermissionError)

	def validate_calendar_owner(self) -> None:
		"""Classes on this account go out with the calendar's Google sign-in, so it must be the member's."""
		if not self.google_calendar:
			return
		if frappe.db.get_value("Google Calendar", self.google_calendar, "user") != self.member:
			frappe.throw(
				_("Choose a Google Calendar that belongs to the account's member."), frappe.PermissionError
			)
