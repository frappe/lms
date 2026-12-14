"""Inviting a batch's learners to its live classes."""

from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import cint, get_email_address, nowdate
from pypika.terms import LiteralValue

from lms.lms.access.course import render_condition
from lms.lms.roles import Member
from lms.lms.student_view import batch_learners

# What LMS makes calendar Events for.
EVENT_DOCTYPES = ("LMS Live Class", "LMS Certificate Request")


def add_event_participants(event: Document, users: list[str]) -> None:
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


def invite_to_event(event: Document, users: list[str]) -> None:
	"""Add guests and save the event, so Frappe pushes them to Google, which sends
	their invites. Adding the rows alone never reaches Google."""
	users = list(users)
	if not users:
		return
	add_event_participants(event, users)
	event.reload()
	# nosemgrep: lms-unjustified-ignore-permissions - the private event belongs to its creator; a self-enrolling learner's save only pushes the guest list
	event.save(ignore_permissions=True)


def hide_guest_list(event: Document, calendar: str) -> bool:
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


def invite_learners(event: Document, users: list[str]) -> bool:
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


def set_invite_status(live_class: str, status: str, attempts: int) -> None:
	frappe.db.set_value(
		"LMS Live Class",
		live_class,
		{"invite_status": status, "invite_attempts": attempts},
		update_modified=False,
	)


def notify_hosts_of_missing_invites(live_class: str) -> None:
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


def retry_pending_invites() -> None:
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


def add_learner_to_live_classes(batch: str) -> None:
	"""Invite a learner who joins the batch to its upcoming live classes. In the
	background, after the enrollment commits: each class costs several Google
	calls, too slow to make inside the enrollment request. A job finding no one
	missing returns before calling Google, so a bulk import's later jobs are cheap."""
	for live_class in get_upcoming_classes(batch):
		frappe.enqueue(
			send_learner_invites,
			queue="short",
			enqueue_after_commit=True,
			now=frappe.flags.in_test,
			live_class=live_class,
			count_attempt=False,
		)


def get_upcoming_classes(batch: str) -> list[str]:
	return frappe.get_all(
		"LMS Live Class",
		{"batch_name": batch, "event": ["is", "set"], "date": [">=", nowdate()]},
		pluck="name",
	)


def remove_learner_from_live_classes(batch: str, member: str) -> None:
	"""Take a learner removed from the batch off its upcoming classes, in the background."""
	for live_class in get_upcoming_classes(batch):
		frappe.enqueue(
			withdraw_invite,
			queue="short",
			enqueue_after_commit=True,
			now=frappe.flags.in_test,
			live_class=live_class,
			member=member,
		)


def withdraw_invite(live_class: str, member: str) -> None:
	cls = frappe.db.get_value(
		"LMS Live Class", live_class, ["event", "batch_name", "host", "owner"], as_dict=True, for_update=True
	)
	if not cls or not frappe.db.exists("Event", cls.event):
		return
	if member in (cls.host, cls.owner, *get_batch_instructors(cls.batch_name)):
		return
	if frappe.db.exists("LMS Batch Enrollment", {"batch": cls.batch_name, "member": member}):
		return
	event = frappe.get_doc("Event", cls.event)
	guests = [guest for guest in event.event_participants if guest.reference_docname != member]
	if len(guests) == len(event.event_participants):
		return
	event.set("event_participants", guests)
	# nosemgrep: lms-unjustified-ignore-permissions - the class's own event; removing the learner was already authorised
	event.save(ignore_permissions=True)


def event_has_permission(doc: Document, ptype: str | None = None, user: str | None = None) -> bool:
	"""An Event lists its guests' emails, so a learner reads no class's or evaluation's Event;
	LMS shows them the class."""
	user = user or frappe.session.user
	if doc.owner == user or not Member(user).is_learner_only:
		return True
	return not any(frappe.db.exists(doctype, {"event": doc.name}) for doctype in EVENT_DOCTYPES)


def get_event_query_conditions(user: str | None = None, **kwargs: Any) -> str:
	"""List-read counterpart of :func:`event_has_permission`."""
	user = user or frappe.session.user
	if not Member(user).is_learner_only:
		return ""
	event = frappe.qb.DocType("Event")
	condition = event.owner == LiteralValue(frappe.db.escape(user))
	hidden = [frappe.qb.DocType(doctype) for doctype in EVENT_DOCTYPES]
	listed = [
		event.name.notin(frappe.qb.from_(row).select(row.event).where(row.event.isnotnull()))
		for row in hidden
	]
	return render_condition(Bracket(condition | (listed[0] & listed[1])))


def get_batch_instructors(batch: str) -> list[str]:
	return frappe.get_all(
		"Course Instructor", {"parenttype": "LMS Batch", "parent": batch}, pluck="instructor"
	)
