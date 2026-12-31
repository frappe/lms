# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

from datetime import timedelta

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import add_days, cint, format_date, format_time, get_datetime, now_datetime, nowdate
from pypika.terms import LiteralValue

from lms.lms.doctype.lms_batch.lms_batch import ZOOM_REQUEST_TIMEOUT_SECONDS, authenticate
from lms.lms.permissions import (
	CONFERENCING_ACCOUNT_FIELDS,
	authored_batch_condition,
	can_author_batch,
	can_instruct_batch,
	can_use_conferencing_account,
	is_site_administrator,
)


class GoogleCalendarMissingError(frappe.ValidationError):
	"""No usable Google Calendar for a live class. Its own type, so the live class
	form can offer to open the calendar settings instead of only showing text."""


class LMSLiveClass(Document):
	def validate(self):
		self.keep_stored_event()
		self.validate_conferencing_accounts()

	def keep_stored_event(self):
		"""Only create_calendar_event and the invite tries write these, never a save."""
		stored = self.get_doc_before_save() or {}
		for field in ("event", "invite_status", "invite_attempts"):
			self.set(field, stored.get(field))

	def validate_conferencing_accounts(self):
		"""Checked here too, so a class saved directly cannot name someone else's account.
		The create endpoints check before calling Zoom or Google and flag the class."""
		if self.flags.conferencing_account_checked:
			return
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
		if self.event and owns_event(self.owner, self.event):
			# nosemgrep: lms-unjustified-ignore-permissions - the private event's owner alone may delete it; deleting the class was already authorised
			frappe.delete_doc("Event", self.event, force=True, ignore_permissions=True)

	def send_same_day_reminders(self):
		"""The daily reminder runs once, just after midnight. A class scheduled or moved to
		today after that run would never be announced, so remind its learners now. Before
		the run, the daily job covers it, so nobody is reminded twice."""
		if str(self.date) != nowdate() or not self.time or not daily_reminder_ran_today():
			return
		if get_datetime(f"{self.date} {self.time}") <= now_datetime():
			return
		send_reminders_for_class(self)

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
		if event.owner != self.owner:
			frappe.throw(_("This class's calendar event belongs to someone else."), frappe.PermissionError)
		start = f"{self.date} {self.time}"

		event.subject = f"Live Class on {self.title}"
		event.starts_on = start
		event.ends_on = get_datetime(start) + timedelta(minutes=cint(self.duration))
		event.description = self.build_event_description()

		event.save(ignore_permissions=True)

	def create_calendar_event(self):
		calendar = get_live_class_calendar(self.conferencing_provider, self.google_meet_account)

		# Learners are invited so the class reaches their calendar, but one shared
		# invite shows every guest to every other guest. So the event goes to Google
		# with the hosts alone, the guest list is hidden there, and only then are the
		# learners added: their invites go out with no one else's address on them.
		event = self.create_event()
		frappe.db.set_value(self.doctype, self.name, "event", event.name)
		add_event_participants(event, self.get_hosts())
		self.sync_with_google_calendar(event, calendar)
		if self.conferencing_provider == "Google Meet":
			self.add_video_conferencing_to_event(event)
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

	def add_video_conferencing_to_event(self, event):
		event.reload()
		event.update(
			{
				"add_video_conferencing": 1,
			}
		)
		event.save()
		event.reload()
		google_meet_link = event.google_meet_link
		if google_meet_link:
			frappe.db.set_value(
				self.doctype,
				self.name,
				{
					"start_url": google_meet_link,
					"join_url": google_meet_link,
				},
			)


def owns_event(user, event):
	"""A class's event is made in the request that made the class, so by the class's owner."""
	return frappe.db.get_value("Event", event, "owner") == user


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


def get_live_class_calendar(conferencing_provider, google_meet_account=None):
	"""The Google Calendar a live class goes on, or an error if there is none. Every
	class goes on one, since Google Calendar sends the invites; a Google Meet class
	also gets its Meet link from the event."""
	if conferencing_provider == "Google Meet":
		calendar = frappe.db.get_value("LMS Google Meet Settings", google_meet_account, "google_calendar")
		if not calendar:
			frappe.throw(
				_("Add a Google Calendar to this Google Meet account to schedule classes."),
				GoogleCalendarMissingError,
			)
	else:
		calendar = frappe.db.get_value("Google Calendar", {"user": frappe.session.user, "enable": 1}, "name")
		if not calendar:
			frappe.throw(
				_("A Google Calendar connection is needed to send invites for live classes."),
				GoogleCalendarMissingError,
			)

	ensure_calendar_can_send_invites(calendar)
	return calendar


def ensure_calendar_can_send_invites(calendar):
	"""A calendar that exists can still be unusable. Never authorised, its sync fails
	after the class is half made; with push off, nothing reaches Google and no
	learner is invited, silently."""
	doc = frappe.get_doc("Google Calendar", calendar)
	if not doc.get_password("refresh_token", raise_exception=False):
		frappe.throw(
			_("Authorise your Google Calendar to schedule classes."),
			GoogleCalendarMissingError,
		)
	if not doc.push_to_google_calendar:
		frappe.throw(
			_("Turn on Push to Google Calendar to schedule classes."),
			GoogleCalendarMissingError,
		)


def add_event_participants(event, emails):
	for email in emails:
		# nosemgrep: lms-unjustified-ignore-permissions - a self-enrolling learner has no create permission on Event Participants; the boundary is the enrollment
		frappe.get_doc(
			{
				"doctype": "Event Participants",
				"reference_doctype": "User",
				"reference_docname": email,
				"email": email,
				"parent": event.name,
				"parenttype": "Event",
				"parentfield": "event_participants",
			}
		).insert(ignore_permissions=True)


def invite_to_event(event, emails):
	"""Add guests and save the event, so Frappe pushes them to Google, which sends
	their invites. Adding the rows alone never reaches Google."""
	emails = list(emails)
	if not emails:
		return
	add_event_participants(event, emails)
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


def invite_learners(event, emails) -> bool:
	"""Returns whether Google took the invites."""
	frappe.db.savepoint("invite_learners")
	try:
		invite_to_event(event, emails)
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
	event_name, batch, owner = frappe.db.get_value(
		"LMS Live Class", live_class, ["event", "batch_name", "owner"]
	)
	# No event, one deleted since, or someone else's: nothing to invite anyone to.
	if not event_name or not owns_event(owner, event_name):
		return True

	event = frappe.get_doc("Event", event_name)
	# An event from before this was Public, readable by any staff member and in
	# their event digests, so adding learners there would expose them.
	if event.event_type != "Private":
		return True

	invited = {guest.email for guest in event.event_participants}
	learners = frappe.get_all("LMS Batch Enrollment", {"batch": batch}, pluck="member")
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


def send_live_class_reminder():
	classes = frappe.get_all(
		"LMS Live Class",
		{
			"date": nowdate(),
		},
		["name", "batch_name", "title", "date", "time"],
	)

	for live_class in classes:
		send_reminders_for_class(live_class)


def send_reminders_for_class(live_class):
	students = frappe.get_all(
		"LMS Batch Enrollment",
		{"batch": live_class.batch_name},
		["member", "member_name"],
	)
	for student in students:
		send_mail(live_class, student)


def daily_reminder_ran_today() -> bool:
	last_run = frappe.db.get_value(
		"Scheduled Job Type",
		{"method": "lms.lms.doctype.lms_live_class.lms_live_class.send_live_class_reminder"},
		"last_execution",
	)
	return bool(last_run) and str(get_datetime(last_run).date()) == nowdate()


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
		recipients=student.member,
		subject=subject,
		template=template,
		args=args,
		header=[_(f"Class Reminder: {live_class.title}"), "orange"],
	)


# A class nobody joined stays at 0 attendees and would otherwise be fetched every hour forever.
ATTENDANCE_DAYS = 7


def update_attendance():
	"""Hourly. Records who joined the past week's Zoom classes that have no attendance yet."""
	past_live_classes = frappe.get_all(
		"LMS Live Class",
		{
			"uuid": ["is", "set"],
			"attendees": ["is", "not set"],
			"conferencing_provider": ["!=", "Google Meet"],
			"date": ["between", [add_days(nowdate(), -ATTENDANCE_DAYS), nowdate()]],
		},
		["name", "uuid", "zoom_account"],
	)

	for live_class in past_live_classes:
		# One class failing, as one not held yet does, must not stop the others.
		frappe.db.savepoint("attendance")
		try:
			attendance_data = get_attendance(live_class)
			create_attendance(live_class, attendance_data)
			update_attendees_count(live_class, attendance_data)
		except Exception:
			frappe.db.rollback(save_point="attendance")
			frappe.log_error(title=f"Could not record the attendance of live class {live_class.name}")


def get_attendance(live_class):
	headers = {
		"Authorization": "Bearer " + authenticate(live_class.zoom_account),
		"content-type": "application/json",
	}

	encoded_uuid = requests.utils.quote(live_class.uuid, safe="")
	# Zoom asks for these to be encoded twice.
	if live_class.uuid.startswith("/") or "//" in live_class.uuid:
		encoded_uuid = requests.utils.quote(encoded_uuid, safe="")
	response = requests.get(
		f"https://api.zoom.us/v2/past_meetings/{encoded_uuid}/participants",
		headers=headers,
		timeout=ZOOM_REQUEST_TIMEOUT_SECONDS,
	)

	# Zoom knows no past meeting: the class has not been held, or never was.
	if response.status_code == 404:
		return []
	if response.status_code != 200:
		frappe.throw(
			_("Failed to fetch attendance data from Zoom for class {0}: {1}").format(
				live_class, response.text
			)
		)

	data = response.json()
	return data.get("participants", [])


def create_attendance(live_class, data):
	for participant in data:
		member = frappe.db.get_value("User", {"email": participant.get("user_email") or ""})
		# A guest who joined with an address no user has is counted, not listed.
		if not member:
			continue
		doc = frappe.new_doc("LMS Live Class Participant")
		doc.live_class = live_class.name
		doc.member = member
		doc.joined_at = get_datetime(participant.get("join_time"))
		doc.left_at = get_datetime(participant.get("leave_time"))
		doc.duration = get_minutes(participant.get("duration"))
		doc.insert()


def update_attendees_count(live_class, data):
	frappe.db.set_value("LMS Live Class", live_class.name, "attendees", len(data))


def get_minutes(duration_in_seconds):
	if duration_in_seconds:
		return int(duration_in_seconds) // 60
	return 0


def has_permission(doc, ptype="read", user=None):
	user = user or frappe.session.user
	roles = frappe.get_roles(user)
	if "Moderator" in roles:
		return True

	if ptype not in ("read", "select", "print"):
		# Only the batch's instructors schedule and change its classes; a tagged
		# evaluator keeps read access below.
		if not can_instruct_batch(doc.batch_name, user=user):
			return False
		# Authorise the stored batch too, or a submitted batch_name moves the class.
		stored = None if doc.is_new() else frappe.db.get_value("LMS Live Class", doc.name, "batch_name")
		return not stored or can_instruct_batch(stored, user=user)

	# "Batch Evaluator" keeps its existing blanket read; any other tagged
	# instructor/evaluator (e.g. Course Creator) is scoped to their own batch.
	if "Batch Evaluator" in roles or can_author_batch(doc.batch_name, user=user):
		return True

	return frappe.db.exists(
		"LMS Batch Enrollment",
		{"batch": doc.batch_name, "member": user},
	)


def get_permission_query_conditions(user=None):
	"""List-read counterpart of has_permission above.

	has_permission is never consulted on a list or report query, so without this
	the enrolment check is enforced on the single-doc read and dropped on the
	list read — which is how every batch's Zoom `start_url` was readable by any
	authenticated user.
	"""
	user = user or frappe.session.user
	if is_site_administrator(user):
		return ""

	roles = frappe.get_roles(user)
	if "Moderator" in roles or "Batch Evaluator" in roles:
		return ""

	live_class = frappe.qb.DocType("LMS Live Class")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	member = LiteralValue(frappe.db.escape(user))
	enrolled = frappe.qb.from_(enrollment).select(enrollment.batch).where(enrollment.member == member)
	condition = Bracket(
		live_class.batch_name.isin(enrolled) | authored_batch_condition(live_class.batch_name, user)
	)
	return condition.get_sql(with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"')


def event_has_permission(doc, ptype="read", user=None):
	"""A class's event lists every invited learner by login email, so only those who run the class open it."""
	user = user or frappe.session.user
	live_class = frappe.db.get_value(
		"LMS Live Class", {"event": doc.name}, ["batch_name", "host"], as_dict=True
	)
	if live_class and user not in (doc.owner, live_class.host):
		if not can_author_batch(live_class.batch_name, user=user):
			return False
	# Not True: Frappe 15 would then skip its own rule for events.
	return None


def event_query_conditions(user=None):
	"""List-read counterpart of event_has_permission."""
	user = user or frappe.session.user
	if is_site_administrator(user) or "Moderator" in frappe.get_roles(user):
		return ""

	event = frappe.qb.DocType("Event")
	live_class = frappe.qb.DocType("LMS Live Class")
	member = LiteralValue(frappe.db.escape(user))
	class_events = frappe.qb.from_(live_class).select(live_class.event).where(live_class.event.isnotnull())
	run_by_user = class_events.where(
		(live_class.host == member) | authored_batch_condition(live_class.batch_name, user)
	)
	condition = Bracket(
		event.name.notin(class_events) | (event.owner == member) | event.name.isin(run_by_user)
	)
	return condition.get_sql(with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"')
