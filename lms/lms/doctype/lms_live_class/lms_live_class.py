# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

from datetime import timedelta

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import (
	cint,
	format_date,
	format_time,
	get_datetime,
	getdate,
)
from pypika.terms import LiteralValue

from lms.lms.access.batch import (
	CONFERENCING_ACCOUNT_FIELDS,
	authored_batch_condition,
	can_run_live_classes,
	can_use_conferencing_account,
	is_batch_staff,
)
from lms.lms.evaluations.meetings import delete_event
from lms.lms.live_classes.invites import add_event_participants, get_batch_instructors, send_learner_invites
from lms.lms.live_classes.reminders import try_reminding_class
from lms.lms.roles import Member
from lms.lms.schedule_utils import now_in
from lms.lms.services.conferencing import ConferencingService


class LMSLiveClass(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		attendees: DF.Int
		auto_recording: DF.Literal["No Recording", "Local", "Cloud"]
		batch_name: DF.Link | None
		conferencing_provider: DF.Literal["Zoom", "Google Meet"]
		date: DF.Date
		description: DF.Text | None
		duration: DF.Int
		event: DF.Link | None
		google_meet_account: DF.Link | None
		host: DF.Link
		invite_attempts: DF.Int
		invite_status: DF.Literal["", "Retrying", "Failed"]
		join_url: DF.SmallText | None
		meeting_id: DF.Data | None
		password: DF.Password | None
		reminder_sent: DF.Check
		start_url: DF.SmallText | None
		time: DF.Time
		timezone: DF.Data
		title: DF.Data
		uuid: DF.Data | None
		zoom_account: DF.Link | None
	# end: auto-generated types

	def validate(self) -> None:
		self.validate_event_unchanged()
		self.validate_conferencing_accounts()
		if self.has_value_changed("date"):
			self.reminder_sent = 0

	def validate_event_unchanged(self) -> None:
		"""Only create_calendar_event links the class's own Event, so no save can point it at another."""
		stored = self.get_doc_before_save()
		if (stored.event if stored else None) != (self.event or None):
			frappe.throw(_("The class's calendar event is set by LMS and cannot be changed."))

	def validate_conferencing_accounts(self) -> None:
		"""A class may name only an account its scheduler may use, however it is saved."""
		batch_changed = self.has_value_changed("batch_name")
		for doctype, field in CONFERENCING_ACCOUNT_FIELDS.items():
			if self.get(field) and (batch_changed or self.has_value_changed(field)):
				check_class_can_use_account(doctype, self.get(field), self.batch_name)

	def after_insert(self) -> None:
		self.create_calendar_event()

	def on_update(self) -> None:
		if self.has_value_changed("date"):
			self.send_same_day_reminders()

		if not self.event:
			return

		if (
			not self.has_value_changed("date")
			and not self.has_value_changed("time")
			and not self.has_value_changed("duration")
			and not self.has_value_changed("title")
		):
			return

		self._update_linked_event()

	def on_trash(self) -> None:
		frappe.db.delete("LMS Live Class Participant", {"live_class": self.name})

	def after_delete(self) -> None:
		# The event is private, so only its creator may delete it directly. Whoever may
		# delete the live class may remove its event with it, as _update_linked_event
		# already saves it on their behalf.
		if self.event:
			delete_event(self.event)

	def send_same_day_reminders(self) -> None:
		"""A class scheduled or moved to later today is announced now, not by the daily run."""
		now = now_in(self.timezone)
		if getdate(self.date) != now.date() or not self.time or self.reminder_sent:
			return
		if get_datetime(f"{self.date} {self.time}") <= now:
			return
		try_reminding_class(self)
		if not self.reminder_sent:
			frappe.msgprint(
				_("The class is saved, but its learners could not be sent a reminder."),
				indicator="orange",
				alert=True,
			)

	def get_hosts(self) -> list[str]:
		"""Whoever scheduled the class, its host, and the batch's instructors."""
		hosts = {frappe.session.user, *get_batch_instructors(self.batch_name)}
		if self.host:
			hosts.add(self.host)
		return list(hosts)

	def build_event_description(self) -> str:
		description = f"A Live Class has been scheduled on {format_date(self.date, 'medium')} at {format_time(self.time, 'hh:mm a')}."
		if self.join_url:
			description += f" Click on this link to join. {self.join_url}. \n\n"
		if self.description:
			description += f"{self.description}"
		return description

	def _update_linked_event(self) -> None:
		event = frappe.get_doc("Event", self.event)
		# The Event was made in the request that made the class, so by the class's owner.
		if event.owner != self.owner:
			frappe.throw(_("This class's calendar event belongs to someone else."), frappe.PermissionError)
		start = f"{self.date} {self.time}"

		event.subject = f"Live Class on {self.title}"
		event.starts_on = start
		event.ends_on = get_datetime(start) + timedelta(minutes=cint(self.duration))
		event.description = self.build_event_description()

		# nosemgrep: lms-unjustified-ignore-permissions - the private event belongs to whoever scheduled the class; changing the class was already authorised
		event.save(ignore_permissions=True)

	def create_calendar_event(self) -> None:
		service = ConferencingService.for_document(self)
		calendar = service.get_calendar()

		# Learners are invited so the class reaches their calendar, but one shared
		# invite shows every guest to every other guest. So the event goes to Google
		# with the hosts alone, the guest list is hidden there, and only then are the
		# learners added: their invites go out with no one else's address on them.
		event = self.create_event()
		self.db_set("event", event.name)
		add_event_participants(event, self.get_hosts())
		self.sync_with_google_calendar(event, calendar)
		service.add_to_event(self, event)
		send_learner_invites(self.name)

	def create_event(self) -> Document:
		start = f"{self.date} {self.time}"

		event = frappe.new_doc("Event")
		event.update(
			{
				"doctype": "Event",
				"subject": f"Live Class on {self.title}",
				# Private, with no Frappe reminder: a public event lands in every staff
				# member's daily event digest, and LMS sends its own class reminders.
				"event_type": "Private",
				"send_reminder": 0,
				"starts_on": start,
				"ends_on": get_datetime(start) + timedelta(minutes=cint(self.duration)),
			}
		)

		event.save()
		return event

	def sync_with_google_calendar(self, event: Document, calendar: str) -> None:
		event.reload()
		update_data = {
			"sync_with_google_calendar": 1,
			"google_calendar": calendar,
			"description": self.build_event_description(),
		}
		event.update(update_data)
		event.save()


def check_class_can_use_account(doctype: str, account: str, batch: str) -> None:
	"""A live class may use the batch's own account or one the user may use anyway. A
	missing account gets the same message, so it does not reveal which accounts exist."""
	if not can_use_conferencing_account(doctype, account, batch):
		frappe.throw(
			_(
				"You can't use this account for this batch's live classes. Use your own account or the one set on the batch."
			),
			frappe.PermissionError,
		)


def has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True

	if ptype not in ("read", "select", "print"):
		# Only the batch's editors and conductors schedule and change its classes; a
		# grader keeps read access below.
		if not can_run_live_classes(doc.batch_name, user=user):
			return False
		# Authorise the stored batch too, or a submitted batch_name moves the class.
		stored = None if doc.is_new() else frappe.db.get_value("LMS Live Class", doc.name, "batch_name")
		return not stored or can_run_live_classes(stored, user=user)

	# Batch staff read the class; the host link stays at permlevel 1 for Moderators.
	if is_batch_staff(doc.batch_name, user=user):
		return True
	return bool(frappe.db.exists("LMS Batch Enrollment", {"batch": doc.batch_name, "member": user}))


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of has_permission above: enrolled, or staff of the class's batch."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""

	live_class = frappe.qb.DocType("LMS Live Class")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	member = LiteralValue(frappe.db.escape(user))
	enrolled = frappe.qb.from_(enrollment).select(enrollment.batch).where(enrollment.member == member)
	condition = Bracket(
		live_class.batch_name.isin(enrolled) | authored_batch_condition(live_class.batch_name, user)
	)
	return condition.get_sql(with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"')
