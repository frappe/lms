# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.core.doctype.user.user import User
from frappe.model.document import Document
from frappe.utils import get_time, getdate

from lms.lms.roles import Role

if TYPE_CHECKING:
	from lms.lms.doctype.evaluator_slot.evaluator_slot import EvaluatorSlot


class EvaluatorSchedule(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.evaluator_slot.evaluator_slot import EvaluatorSlot

		evaluator: DF.Link
		full_name: DF.Data | None
		schedule: DF.Table[EvaluatorSlot]
		unavailable_from: DF.Date | None
		unavailable_to: DF.Date | None
		user_image: DF.AttachImage | None
		username: DF.Data | None
	# end: auto-generated types

	def validate(self) -> None:
		self.validate_time_slots()
		self.validate_unavailability()

	def validate_unavailability(self) -> None:
		if bool(self.unavailable_from) != bool(self.unavailable_to):
			frappe.throw(_("Set both dates of the time off, or clear it."), title=_("Time off incomplete"))
		if (
			self.unavailable_from
			and self.unavailable_to
			and getdate(self.unavailable_to) < getdate(self.unavailable_from)
		):
			frappe.throw(_("Unavailable From Date cannot be greater than Unavailable To Date"))

	def validate_time_slots(self) -> None:
		for schedule in self.schedule:
			validate_slot_time(str(schedule.start_time or ""))
			validate_slot_time(str(schedule.end_time or ""))
		for schedule in self.schedule:
			if get_time(schedule.start_time) >= get_time(schedule.end_time):
				frappe.throw(_("Start Time cannot be greater than End Time"))

			self.validate_overlaps(schedule)

	def validate_overlaps(self, schedule: "EvaluatorSlot") -> None:
		same_day_slots = [x for x in self.schedule if x.day == schedule.day and x.name != schedule.name]
		overlap = False

		for slot in same_day_slots:
			if get_time(schedule.start_time) <= get_time(slot.start_time) < get_time(schedule.end_time):
				overlap = True
			if get_time(schedule.start_time) < get_time(slot.end_time) <= get_time(schedule.end_time):
				overlap = True
			if get_time(slot.start_time) < get_time(schedule.start_time) and get_time(
				schedule.end_time
			) < get_time(slot.end_time):
				overlap = True

			if overlap:
				frappe.throw(_("Slot Times are overlapping for some schedules."))


def ensure_evaluator_schedule(user: str) -> "EvaluatorSchedule":
	"""The user's schedule, made empty when missing. Callers decide who may hold one."""
	if frappe.db.exists("Evaluator Schedule", user):
		return frappe.get_doc("Evaluator Schedule", user)
	doc = frappe.new_doc("Evaluator Schedule")
	doc.evaluator = user
	# `autoname: field:evaluator` makes the evaluator the primary key, so a
	# concurrent first write is a duplicate rather than a second row.
	frappe.db.savepoint("create_evaluator")
	try:
		# nosemgrep: lms-unjustified-ignore-permissions - an evaluator's own empty schedule; LMS Evaluators hold no Evaluator Schedule create
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point="create_evaluator")
		return frappe.get_doc("Evaluator Schedule", user)
	return doc


def sync_evaluator_schedule(user: User, method: str | None = None) -> None:
	"""User hook: every holder of the evaluator role has a schedule. Revoking the role keeps
	it, as certificates may name the evaluator; can_grade makes it unbookable."""
	# Every User save runs this: an existing schedule costs one query, not a document load.
	if Role.EVALUATOR in {row.role for row in user.roles} and not frappe.db.exists(
		"Evaluator Schedule", user.name
	):
		ensure_evaluator_schedule(user.name)


def delete_evaluator_schedule(user: User, method: str | None = None) -> None:
	"""User hook: a deleted user's schedule goes with them."""
	# nosemgrep: lms-unjustified-ignore-permissions - deleting the User was already authorised
	frappe.delete_doc(
		"Evaluator Schedule", user.name, ignore_permissions=True, ignore_missing=True, force=True
	)


def validate_slot_time(value: str) -> str:
	"""`get_time` raises a bare ValueError from dateutil on junk, which reaches
	the client as a 500 instead of a message."""
	if not isinstance(value, str) or not value.strip():
		frappe.throw(_("A time is required."))

	try:
		get_time(value.strip())
	except (ValueError, OverflowError):
		frappe.throw(_("{0} is not a valid time.").format(value))

	return value.strip()
