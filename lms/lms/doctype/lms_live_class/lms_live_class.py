# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

from datetime import timedelta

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
	get_email_address,
	now_datetime,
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
from lms.lms.learner_access import get_readable_list
from lms.lms.roles import Member, get_user_by_email
from lms.lms.services.conferencing import ConferencingService, ZoomService
from lms.lms.student_view import batch_learners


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

	def validate(self):
		self.validate_conferencing_accounts()
		if self.has_value_changed("date"):
			self.reminder_sent = 0

	def validate_conferencing_accounts(self):
		"""A class may name only an account its scheduler may use, however it is saved."""
		batch_changed = self.has_value_changed("batch_name")
		for doctype, field in CONFERENCING_ACCOUNT_FIELDS.items():
			if self.get(field) and (batch_changed or self.has_value_changed(field)):
				check_class_can_use_account(doctype, self.get(field), self.batch_name)

	def after_insert(self):
		self.create_calendar_event()

	def on_update(self):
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

	def after_delete(self):
		# The event is private, so only its creator may delete it directly. Whoever may
		# delete the live class may remove its event with it, as _update_linked_event
		# already saves it on their behalf.
		if self.event:
			# nosemgrep: lms-unjustified-ignore-permissions - the private event's owner alone may delete it; deleting the class was already authorised
			frappe.delete_doc("Event", self.event, force=True, ignore_permissions=True)

	def send_same_day_reminders(self):
		"""A class scheduled or moved to later today is announced now, not by the daily run."""
		if str(self.date) != nowdate() or not self.time or self.reminder_sent:
			return
		if get_datetime(f"{self.date} {self.time}") <= now_datetime():
			return
		try_reminding_class(self)
		if not self.reminder_sent:
			frappe.msgprint(
				_("The class is saved, but its learners could not be sent a reminder."),
				indicator="orange",
				alert=True,
			)

	def get_hosts(self):
		"""Whoever scheduled the class, its host, and the batch's instructors."""
		hosts = {frappe.session.user, *get_batch_instructors(self.batch_name)}
		if self.host:
			hosts.add(self.host)
		return list(hosts)

	def build_event_description(self):
		description = f"A Live Class has been scheduled on {format_date(self.date, 'medium')} at {format_time(self.time, 'hh:mm a')}."
		if self.join_url:
			description += f" Click on this link to join. {self.join_url}. \n\n"
		if self.description:
			description += f"{self.description}"
		return description

	def _update_linked_event(self):
		event = frappe.get_doc("Event", self.event)
		start = f"{self.date} {self.time}"

		event.subject = f"Live Class on {self.title}"
		event.starts_on = start
		event.ends_on = get_datetime(start) + timedelta(minutes=cint(self.duration))
		event.description = self.build_event_description()

		# nosemgrep: lms-unjustified-ignore-permissions - the private event belongs to whoever scheduled the class; changing the class was already authorised
		event.save(ignore_permissions=True)

	def create_calendar_event(self):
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

	def create_event(self):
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

	def sync_with_google_calendar(self, event, calendar):
		event.reload()
		update_data = {
			"sync_with_google_calendar": 1,
			"google_calendar": calendar,
			"description": self.build_event_description(),
		}
		event.update(update_data)
		event.save()


def check_class_can_use_account(doctype, account, batch):
	"""A live class may use the batch's own account or one the user may use anyway. A
	missing account gets the same message, so it does not reveal which accounts exist."""
	if not can_use_conferencing_account(doctype, account, batch):
		frappe.throw(
			_(
				"You can't use this account for this batch's live classes. Use your own account or the one set on the batch."
			),
			frappe.PermissionError,
		)


def add_event_participants(event, users):
	for user in users:
		# nosemgrep: lms-unjustified-ignore-permissions - a self-enrolling learner has no create permission on Event Participants; the boundary is the enrollment
		frappe.get_doc(
			{
				"doctype": "Event Participants",
				"reference_doctype": "User",
				"reference_docname": user,
				"email": get_email_address(user),
				"parent": event.name,
				"parenttype": "Event",
				"parentfield": "event_participants",
			}
		).insert(ignore_permissions=True)


def invite_to_event(event, users):
	"""Add guests and save the event, so Frappe pushes them to Google, which sends
	their invites. Adding the rows alone never reaches Google."""
	users = list(users)
	if not users:
		return
	add_event_participants(event, users)
	event.reload()
	# nosemgrep: lms-unjustified-ignore-permissions - the private event belongs to its creator; a self-enrolling learner's save only pushes the guest list
	event.save(ignore_permissions=True)


def hide_guest_list(event, calendar) -> bool:
	"""Stop guests seeing, or inviting, the other guests. Frappe's own sync has no
	setting for this, but it edits Google's copy of the event in place on every
	update, so a setting made here stays. Returns whether it was hidden."""
	from frappe.integrations.doctype.google_calendar.google_calendar import get_google_calendar_object

	event.reload()
	if not event.google_calendar_event_id:
		return False
	try:
		google_calendar, _account = get_google_calendar_object(calendar)
		google_calendar.events().patch(
			calendarId=event.google_calendar_id,
			eventId=event.google_calendar_event_id,
			body={"guestsCanSeeOtherGuests": False, "guestsCanInviteOthers": False},
		).execute()
	except Exception:
		frappe.log_error(title=f"Could not hide the guest list of live class event {event.name}")
		return False
	return True


def invite_learners(event, users) -> bool:
	"""Returns whether Google took the invites."""
	frappe.db.savepoint("invite_learners")
	try:
		invite_to_event(event, users)
	except Exception:
		# Drop the guest rows too, or the learners would look invited and never be
		# retried.
		frappe.db.rollback(save_point="invite_learners")
		frappe.log_error(title=f"Could not invite learners to live class event {event.name}")
		return False
	return True


# Tries before the hosts are told: the one made with the class, then one per
# scheduler tick from retry_pending_invites.
MAX_INVITE_ATTEMPTS = 5


def send_learner_invites(live_class: str, count_attempt: bool = True) -> bool:
	"""Invite the batch's learners who are not on the class's invite yet. If Google
	fails, the class is marked Retrying and tried again on every scheduler tick;
	after MAX_INVITE_ATTEMPTS it is marked Failed, the hosts are told, and the
	class's Retry button takes over. Returns whether every learner is invited.

	An enrollment passes count_attempt=False, so a burst of them during a short
	outage leaves the class to the scheduler instead of using up its tries.

	Never raises, and muted: a failure must not undo the class or the enrollment
	that led here, and Frappe's own Google messages would otherwise reach
	whoever triggered it, which may be an enrolling learner."""
	# Locks the class, so two jobs for it cannot both see the same learners missing
	# and invite them twice; the second waits and finds them invited.
	frappe.db.get_value("LMS Live Class", live_class, "name", for_update=True)

	muted = frappe.flags.mute_messages
	frappe.flags.mute_messages = True
	try:
		invited = invite_missing_learners(live_class)
	except Exception:
		frappe.log_error(title=f"Could not invite learners to live class {live_class}")
		invited = False
	finally:
		frappe.flags.mute_messages = muted

	status, attempts = frappe.db.get_value("LMS Live Class", live_class, ["invite_status", "invite_attempts"])
	if invited:
		if status:
			set_invite_status(live_class, "", 0)
		return True

	attempts = cint(attempts) + (1 if count_attempt else 0)
	if status == "Failed":
		# Already reported. A later enrollment or a retry that fails again leaves it
		# for the Retry button rather than telling the hosts twice.
		set_invite_status(live_class, "Failed", attempts)
	elif attempts >= MAX_INVITE_ATTEMPTS and notified_hosts(live_class):
		set_invite_status(live_class, "Failed", attempts)
	else:
		# Also when the hosts could not be told: still Retrying, the next tick
		# tries the invites again and, failing, the notice.
		set_invite_status(live_class, "Retrying", attempts)
	return False


def notified_hosts(live_class: str) -> bool:
	"""Failed is set only once this succeeds: the scheduler never picks a Failed
	class up again, so a notice lost after it would never be sent."""
	frappe.db.savepoint("notify_hosts")
	try:
		notify_hosts_of_missing_invites(live_class)
	except Exception:
		# No half-sent notices left to be sent again with the next try.
		frappe.db.rollback(save_point="notify_hosts")
		frappe.log_error(title=f"Could not tell the hosts of live class {live_class} about its invites")
		return False
	return True


def invite_missing_learners(live_class: str) -> bool:
	event_name, batch = frappe.db.get_value("LMS Live Class", live_class, ["event", "batch_name"])
	# No event, or one deleted since: nothing to invite anyone to.
	if not event_name or not frappe.db.exists("Event", event_name):
		return True

	event = frappe.get_doc("Event", event_name)
	# An event from before this was Public, readable by any staff member and in
	# their event digests, so adding learners there would expose them.
	if event.event_type != "Private":
		return True

	invited = {guest.reference_docname for guest in event.event_participants}
	learners = frappe.get_all("LMS Batch Enrollment", filters=batch_learners(batch), pluck="member")
	missing = [learner for learner in learners if learner not in invited]
	if not missing:
		return True

	# With push off, Frappe saves the guest rows but never sends them to Google, so
	# the learners would look invited and never be retried.
	if not frappe.db.get_value("Google Calendar", event.google_calendar, "push_to_google_calendar"):
		return False

	# Hidden again before every invite: the guest list shows every learner to every
	# other one until it is.
	if not hide_guest_list(event, event.google_calendar):
		return False
	return invite_learners(event, missing)


def set_invite_status(live_class: str, status: str, attempts: int):
	frappe.db.set_value(
		"LMS Live Class",
		live_class,
		{"invite_status": status, "invite_attempts": attempts},
		update_modified=False,
	)


def notify_hosts_of_missing_invites(live_class: str):
	from frappe.desk.doctype.notification_log.notification_log import make_notification_logs

	from lms.lms.utils import get_lms_route

	cls = frappe.db.get_value(
		"LMS Live Class", live_class, ["title", "batch_name", "host", "owner"], as_dict=True
	)
	hosts = {cls.host, cls.owner, *get_batch_instructors(cls.batch_name)} - {None}
	notification = frappe._dict(
		{
			"subject": _("Learners haven't been invited to {0}").format(frappe.bold(cls.title)),
			"email_content": _(
				"Google Calendar didn't take their invites. Open the class and select Retry to send them."
			),
			"document_type": "LMS Live Class",
			"document_name": live_class,
			"type": "Alert",
			"link": get_lms_route(f"batches/{cls.batch_name}#classes"),
		}
	)
	make_notification_logs(notification, list(hosts))


def retry_pending_invites():
	"""Scheduled. Tries again for upcoming classes whose invites Google failed."""
	classes = frappe.get_all(
		"LMS Live Class",
		{"invite_status": "Retrying", "date": [">=", nowdate()]},
		pluck="name",
	)
	for live_class in classes:
		# One class failing outside Google must not stop the others being retried.
		try:
			send_learner_invites(live_class)
		except Exception:
			frappe.log_error(title=f"Could not retry the invites of live class {live_class}")


@frappe.whitelist(methods=["POST"])
def retry_invites(live_class: str) -> bool:
	"""The Retry button on a class whose learners could not be invited."""
	frappe.get_doc("LMS Live Class", live_class).check_permission("write")
	return send_learner_invites(live_class)


def add_learner_to_live_classes(batch):
	"""Invite a learner who joins the batch to its upcoming live classes. In the
	background, after the enrollment commits: each class costs several Google
	calls, too slow to make inside the enrollment request. A job finding no one
	missing returns before calling Google, so a bulk import's later jobs are cheap."""
	classes = frappe.get_all(
		"LMS Live Class",
		{"batch_name": batch, "event": ["is", "set"], "date": [">=", nowdate()]},
		pluck="name",
	)
	for live_class in classes:
		frappe.enqueue(
			send_learner_invites,
			queue="short",
			enqueue_after_commit=True,
			now=frappe.flags.in_test,
			live_class=live_class,
			count_attempt=False,
		)


def get_batch_instructors(batch: str) -> list[str]:
	return frappe.get_all(
		"Course Instructor", {"parenttype": "LMS Batch", "parent": batch}, pluck="instructor"
	)


def send_live_class_reminder() -> None:
	"""Daily: remind the learners of today's classes not reminded yet. One class failing
	leaves the others, and a re-run reminds nobody twice."""
	classes = frappe.get_all(
		"LMS Live Class",
		{"date": nowdate(), "reminder_sent": 0},
		["name", "batch_name", "title", "date", "time"],
	)
	for live_class in classes:
		try_reminding_class(live_class)


def try_reminding_class(live_class: "LMSLiveClass | frappe._dict") -> None:
	"""Remind the class's learners; a failure, such as no outgoing email account, is logged
	and leaves the class unmarked for the daily run."""
	frappe.db.savepoint("live_class_reminder")
	try:
		send_reminders_for_class(live_class)
	except Exception:
		frappe.db.rollback(save_point="live_class_reminder")
		live_class.reminder_sent = 0
		frappe.log_error(title=f"Could not remind the learners of live class {live_class.name}")


def send_reminders_for_class(live_class: "LMSLiveClass | frappe._dict") -> None:
	"""Queue the reminder for each learner of the class's batch, and mark the class reminded."""
	students = frappe.get_all(
		"LMS Batch Enrollment",
		filters=batch_learners(live_class.batch_name),
		fields=["member", "member_name"],
	)
	for student in students:
		send_mail(live_class, student)
	live_class.reminder_sent = 1
	frappe.db.set_value("LMS Live Class", live_class.name, "reminder_sent", 1, update_modified=False)


def send_mail(live_class, student):
	subject = _("Your class on {0} is today").format(live_class.title)
	template = "live_class_reminder"

	args = {
		"student_name": student.member_name,
		"title": live_class.title,
		"date": live_class.date,
		"time": live_class.time,
		"batch_name": live_class.batch_name,
	}

	frappe.sendmail(
		recipients=get_email_address(student.member),
		subject=subject,
		template=template,
		args=args,
		header=[_("Class Reminder: {0}").format(live_class.title), "orange"],
	)


def update_attendance():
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


def record_attendance(live_class) -> None:
	participants = ZoomService(live_class.zoom_account).get_participants(live_class.uuid)
	for participant in participants:
		member = get_user_by_email(participant.get("user_email") or "")
		# A guest who joined with an address no user has is counted, not listed.
		if not member:
			continue
		doc = frappe.new_doc("LMS Live Class Participant")
		doc.live_class = live_class.name
		doc.member = member
		doc.joined_at = get_datetime(participant.get("join_time"))
		doc.left_at = get_datetime(participant.get("leave_time"))
		doc.duration = cint(participant.get("duration")) // 60
		doc.insert()
	frappe.db.set_value("LMS Live Class", live_class.name, "attendees", len(participants))


@frappe.whitelist(methods=["GET"])
def start_live_class(live_class: str) -> None:
	"""Open a class as its host: redirects the batch's instructors and evaluators to its start link."""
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

	# Staff hold permlevel 1, the host link, so the Batch Evaluator role reads only its batches' classes.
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
