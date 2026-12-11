# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import (
	add_days,
	cint,
	format_date,
	format_time,
	get_datetime,
	get_system_timezone,
	getdate,
	nowdate,
)
from pypika.terms import LiteralValue

from lms.lms.access.batch import (
	CONFERENCING_ACCOUNT_FIELDS,
	authored_batch_condition,
	can_author_batch,
	can_run_live_classes,
	can_use_conferencing_account,
)
from lms.lms.evaluations.meetings import delete_event
from lms.lms.learner_access import get_readable_list
from lms.lms.live_classes.invites import add_event_participants, get_batch_instructors, send_learner_invites
from lms.lms.live_classes.reminders import try_reminding_class
from lms.lms.roles import Member, get_user_by_email
from lms.lms.schedule_utils import now_in
from lms.lms.services.conferencing import ConferencingService, ZoomService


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
		self.validate_conferencing_accounts()
		if self.has_value_changed("date"):
			self.reminder_sent = 0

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
		frappe.db.set_value(self.doctype, self.name, "event", event.name)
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


def update_attendance() -> None:
	"""Hourly: record who joined the past week's Zoom classes that have no attendance yet.
	One class failing, as one not held yet does, leaves the others to be recorded."""
	classes = frappe.get_all(
		"LMS Live Class",
		{
			"uuid": ["is", "set"],
			"attendees": ["is", "not set"],
			"conferencing_provider": ["!=", "Google Meet"],
			"date": ["between", [add_days(nowdate(), -ATTENDANCE_DAYS), nowdate()]],
		},
		["name", "uuid", "zoom_account"],
	)
	for live_class in classes:
		frappe.db.savepoint("attendance")
		try:
			record_attendance(live_class)
		except Exception:
			frappe.db.rollback(save_point="attendance")
			frappe.log_error(title=f"Could not record the attendance of live class {live_class.name}")


# How long after a class its attendance is fetched. A class nobody joined stays at 0 and
# would otherwise be fetched every hour forever.
ATTENDANCE_DAYS = 7


def record_attendance(live_class: frappe._dict) -> None:
	participants = ZoomService(live_class.zoom_account).get_participants(live_class.uuid)
	for participant in participants:
		member = get_user_by_email(participant.get("user_email") or "")
		# A guest who joined with an address no user has is counted, not listed.
		if not member:
			continue
		doc = frappe.new_doc("LMS Live Class Participant")
		doc.live_class = live_class.name
		doc.member = member
		doc.joined_at = to_system_time(participant.get("join_time"))
		doc.left_at = to_system_time(participant.get("leave_time"))
		doc.duration = cint(participant.get("duration")) // 60
		doc.insert()
	frappe.db.set_value("LMS Live Class", live_class.name, "attendees", len(participants))


def to_system_time(utc: str | None) -> datetime | None:
	"""Zoom reports times in UTC; the database stores the site's own time, without an offset."""
	if not utc:
		return None
	return get_datetime(utc).astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


@frappe.whitelist(methods=["GET"])
def start_live_class(live_class: str) -> None:
	"""Open a class as its host: redirects the batch's staff to its start link."""
	details = frappe.db.get_value(
		"LMS Live Class", live_class, ["batch_name", "start_url", "join_url"], as_dict=True
	)
	if not details or not can_author_batch(details.batch_name):
		frappe.throw(_("You cannot start this live class."), frappe.PermissionError)
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = details.start_url or details.join_url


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
	if can_author_batch(doc.batch_name, user=user):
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


LIVE_CLASS_LIST_FIELDS = (
	"name",
	"title",
	"description",
	"date",
	"time",
	"duration",
	"attendees",
	"join_url",
	"conferencing_provider",
	"batch_name",
	"invite_status",
)


@frappe.whitelist(methods=["GET", "POST"])
def get_batch_live_classes(filters: dict) -> list[dict]:
	"""The classes of `filters["batch_name"]` the caller may read, for the batch's Classes tab
	and schedule. Takes `filters` because the page lists them with createListResource."""
	batch = (filters or {}).get("batch_name")
	if not isinstance(batch, str):
		frappe.throw(_("Batch must be a string."))
	return get_readable_list(
		"LMS Live Class",
		filters={"batch_name": batch},
		fields=list(LIVE_CLASS_LIST_FIELDS),
		order_by="date asc, time asc",
	)
