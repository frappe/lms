"""The Google Calendar event of a booked evaluation."""

import frappe
from frappe.integrations.doctype.google_calendar.google_calendar import delete_event_from_google_calendar
from frappe.model.document import Document
from frappe.utils import add_to_date, get_datetime, get_email_address


def get_unscheduled_evaluations() -> list[str]:
	return frappe.get_all(
		"LMS Certificate Request",
		{
			"creation": [">=", add_to_date(get_datetime(), hours=-5)],
			"event": ["is", "not set"],
			"google_meet_link": ["is", "not set"],
			"status": "Upcoming",
		},
		pluck="name",
	)


def book_calendar_event(eval_name: str) -> None:
	"""The request records its Event before Google is called and commits right
	after, so the Event is the marker that stops a second set of invites. Requests
	scheduled before the Event was recorded have only their Meet link."""
	evaluation = get_locked_evaluation(eval_name)
	if evaluation.status == "Cancelled" or evaluation.event or evaluation.google_meet_link:
		return

	# Frappe pushes an Event to Google only with push_to_google_calendar on. Without it
	# the Event below would mark the request scheduled with no invite ever sent.
	calendar = get_invite_calendar(evaluation.evaluator)
	if not calendar:
		return

	event = create_event(evaluation)
	frappe.db.set_value("LMS Certificate Request", eval_name, "event", event.name)
	add_participants(evaluation, event)
	try:
		update_meeting_details(evaluation, event, calendar)
		frappe.db.commit()
	except Exception:
		cancel_google_event(event)
		raise


def get_invite_calendar(evaluator: str) -> str | None:
	return frappe.db.get_value(
		"Google Calendar", {"user": evaluator, "enable": 1, "push_to_google_calendar": 1}, "name"
	)


def get_locked_evaluation(eval_name: str) -> frappe._dict:
	fields = [
		"name",
		"member",
		"member_name",
		"evaluator",
		"date",
		"start_time",
		"end_time",
		"status",
		"event",
		"google_meet_link",
	]
	return frappe.db.get_value("LMS Certificate Request", eval_name, fields, as_dict=1, for_update=True)


def cancel_google_event(event: Document) -> None:
	"""Google sent the invites before the request could keep its Event, so a failure
	past that point would leave a live meeting nothing points at."""
	if not event.google_calendar_event_id:
		return

	try:
		delete_event_from_google_calendar(event)
	except Exception:
		# Reported on its own so it cannot mask the error that triggered the cleanup.
		frappe.log_error(title=f"Could not cancel Google Calendar event {event.name}")


def delete_event(name: str) -> None:
	"""Cancel an evaluation's or live class's meeting on Google, then delete its Event."""
	if not frappe.db.exists("Event", name):
		return
	cancel_google_event(frappe.get_doc("Event", name))
	for communication in frappe.get_all(
		"Communication", {"reference_doctype": "Event", "reference_name": name}, pluck="name"
	):
		# nosemgrep: lms-unjustified-ignore-permissions - the Event's own; learners hold no Communication delete
		frappe.delete_doc("Communication", communication, ignore_permissions=True)
	# Google was told above, with its failure logged, so Event.on_trash must not tell it again.
	# nosemgrep: lms-unjustified-ignore-permissions - an Event LMS made; whoever drops its evaluation or class drops it too
	frappe.delete_doc("Event", name, force=True, ignore_permissions=True, ignore_on_trash=True)


def create_event(evaluation: dict) -> Document:
	event = frappe.get_doc(
		{
			"doctype": "Event",
			"subject": f"Evaluation of {evaluation.member_name}",
			"starts_on": f"{evaluation.date} {evaluation.start_time}",
			"ends_on": f"{evaluation.date} {evaluation.end_time}",
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the Event belongs to the evaluation, and learners may not create Events
	event.insert(ignore_permissions=True)
	return event


def add_participants(evaluation: dict, event: Document) -> None:
	for user in (evaluation.member, evaluation.evaluator):
		email = get_email_address(user)
		contact = frappe.db.get_value("Contact", {"email_id": email}, "name")
		frappe.get_doc(
			{
				"doctype": "Event Participants",
				"reference_doctype": "Contact" if contact else "User",
				"reference_docname": contact or user,
				"email": email,
				"parent": event.name,
				"parenttype": "Event",
				"parentfield": "event_participants",
			}
		).save()


def update_meeting_details(evaluation: dict, event: Document, calendar: str) -> None:
	event.reload()
	event.update(
		{
			"sync_with_google_calendar": 1,
			"add_video_conferencing": 1,
			"google_calendar": calendar,
		}
	)

	# nosemgrep: lms-unjustified-ignore-permissions - same Event, written for the evaluation
	event.save(ignore_permissions=True)
	event.reload()
	frappe.db.set_value(
		"LMS Certificate Request", evaluation.name, "google_meet_link", event.google_meet_link
	)
