# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import base64
from functools import cached_property
from typing import ClassVar

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils import format_datetime

from lms.lms.evaluations.meetings import cancel_google_event

# Bounds how long a provider call can hold the worker if the API stops responding.
# Generous because these are staff actions and an hourly job, not page renders.
REQUEST_TIMEOUT_SECONDS = 30


class GoogleCalendarMissingError(frappe.ValidationError):
	"""No usable Google Calendar for a live class. Its own type, so the live class
	form can offer to open the calendar settings instead of only showing text."""


class ConferencingService:
	"""A live class provider. Every class goes on a Google Calendar, which sends the
	invites; subclasses make the meeting itself."""

	PROVIDER: ClassVar[str]
	ACCOUNT_DOCTYPE: ClassVar[str]
	ACCOUNT_FIELD: ClassVar[str]

	def __init__(self, account: str | None) -> None:
		if not account:
			frappe.throw(_("Please select a {0} account for this batch.").format(self.PROVIDER))
		self.account = account
		self.settings = frappe.get_doc(self.ACCOUNT_DOCTYPE, account)

	@staticmethod
	def for_document(doc: Document) -> "ConferencingService":
		"""The service for the provider and account set on a batch or a live class."""
		service = SERVICES.get(doc.get("conferencing_provider") or "")
		if not service:
			frappe.throw(_("Please select a conferencing provider for this batch."))
		return service(doc.get(service.ACCOUNT_FIELD))

	def schedule(self, live_class: Document) -> None:
		"""Insert `live_class` with its meeting. The account and calendar are checked
		first, so a refused class leaves no meeting behind on the provider."""
		if not self.settings.enabled:
			frappe.throw(_("Please enable the {0} account to use this feature.").format(self.PROVIDER))
		self.get_calendar()
		live_class.conferencing_provider = self.PROVIDER
		live_class.set(self.ACCOUNT_FIELD, self.account)
		self.create_meeting(live_class)
		try:
			live_class.insert()
		except Exception:
			# The meeting already exists; without its class nothing points at it.
			self.cancel_event(live_class)
			self.delete_meeting(live_class)
			raise

	def cancel_event(self, live_class: Document) -> None:
		event = live_class.name and frappe.db.get_value("LMS Live Class", live_class.name, "event")
		if event:
			cancel_google_event(frappe.get_doc("Event", event))

	def get_calendar(self) -> str:
		"""The Google Calendar the class's event goes on."""
		raise NotImplementedError

	def create_meeting(self, live_class: Document) -> None:
		"""Make the meeting and set its links on the unsaved class."""

	def delete_meeting(self, live_class: Document) -> None:
		"""Undo create_meeting, best effort."""

	def add_to_event(self, live_class: Document, event: Document) -> None:
		"""Called once the class's event is synced to Google."""


class ZoomService(ConferencingService):
	PROVIDER = "Zoom"
	ACCOUNT_DOCTYPE = "LMS Zoom Settings"
	ACCOUNT_FIELD = "zoom_account"
	API_URL = "https://api.zoom.us/v2"

	def get_calendar(self) -> str:
		"""The scheduler's own calendar: a Zoom account has none."""
		calendar = frappe.db.get_value("Google Calendar", {"user": frappe.session.user, "enable": 1}, "name")
		if not calendar:
			frappe.throw(
				_("A Google Calendar connection is needed to send invites for live classes."),
				GoogleCalendarMissingError,
			)
		ensure_calendar_can_send_invites(calendar)
		return calendar

	@cached_property
	def headers(self) -> dict[str, str]:
		return {"Authorization": "Bearer " + self.get_access_token(), "content-type": "application/json"}

	def get_access_token(self) -> str:
		if not self.settings.enabled:
			frappe.throw(_("Please enable the zoom account to use this feature."))
		secret = self.settings.get_password(fieldname="client_secret", raise_exception=False) or ""
		credentials = base64.b64encode(f"{self.settings.client_id}:{secret}".encode()).decode()
		response = requests.post(
			"https://zoom.us/oauth/token",
			params={"grant_type": "account_credentials", "account_id": self.settings.account_id},
			headers={"Authorization": f"Basic {credentials}"},
			timeout=REQUEST_TIMEOUT_SECONDS,
		)
		return response.json()["access_token"]

	def create_meeting(self, live_class: Document) -> None:
		payload = {
			"topic": live_class.title,
			"start_time": format_datetime(f"{live_class.date} {live_class.time}", "yyyy-MM-ddTHH:mm:ssZ"),
			"duration": live_class.duration,
			"agenda": live_class.description,
			"timezone": live_class.timezone,
			"settings": {
				"private_meeting": True,
				"auto_recording": zoom_recording(live_class.auto_recording),
			},
		}
		response = requests.post(
			f"{self.API_URL}/users/me/meetings",
			headers=self.headers,
			json=payload,
			timeout=REQUEST_TIMEOUT_SECONDS,
		)
		if response.status_code != 201:
			frappe.throw(_("Error creating live class. Please try again. {0}").format(response.text))
		meeting = response.json()
		live_class.update(
			{
				"start_url": meeting.get("start_url"),
				"join_url": meeting.get("join_url"),
				"meeting_id": meeting.get("id"),
				"uuid": meeting.get("uuid"),
				"password": meeting.get("password"),
			}
		)

	def delete_meeting(self, live_class: Document) -> None:
		"""Logged deferred, because the save's error rolls back the request and an
		Error Log written in it would go with it."""
		try:
			response = requests.delete(
				f"{self.API_URL}/meetings/{live_class.meeting_id}",
				headers=self.headers,
				timeout=REQUEST_TIMEOUT_SECONDS,
			)
			if response.ok:
				return
			detail = f"Zoom answered {response.status_code}: {response.text}"
		except Exception:
			detail = frappe.get_traceback()
		frappe.log_error(
			title=f"Could not delete orphaned Zoom meeting {live_class.meeting_id}",
			message=detail,
			defer_insert=True,
		)

	def get_participants(self, uuid: str) -> list[dict]:
		"""Who joined a past meeting, as Zoom reports them."""
		encoded_uuid = requests.utils.quote(uuid, safe="")
		participants = []
		params = {"page_size": 300}
		while True:
			response = requests.get(
				f"{self.API_URL}/past_meetings/{encoded_uuid}/participants",
				headers=self.headers,
				params=params,
				timeout=REQUEST_TIMEOUT_SECONDS,
			)
			if response.status_code != 200:
				frappe.throw(_("Failed to fetch attendance data from Zoom: {0}").format(response.text))
			page = response.json()
			participants.extend(page.get("participants", []))
			if not page.get("next_page_token"):
				return participants
			params["next_page_token"] = page["next_page_token"]


class GoogleMeetService(ConferencingService):
	PROVIDER = "Google Meet"
	ACCOUNT_DOCTYPE = "LMS Google Meet Settings"
	ACCOUNT_FIELD = "google_meet_account"

	def get_calendar(self) -> str:
		"""The account's calendar, which LMSGoogleMeetSettings keeps its member's own."""
		calendar = self.settings.google_calendar
		if not calendar:
			frappe.throw(
				_("Add a Google Calendar to this Google Meet account to schedule classes."),
				GoogleCalendarMissingError,
			)
		ensure_calendar_can_send_invites(calendar)
		return calendar

	def add_to_event(self, live_class: Document, event: Document) -> None:
		"""Google makes the Meet link on the event; host and learners share it."""
		event.reload()
		event.add_video_conferencing = 1
		event.save()
		event.reload()
		if event.google_meet_link:
			frappe.db.set_value(
				live_class.doctype,
				live_class.name,
				{"start_url": event.google_meet_link, "join_url": event.google_meet_link},
			)


SERVICES: dict[str, type[ConferencingService]] = {
	service.PROVIDER: service for service in (ZoomService, GoogleMeetService)
}


def zoom_recording(auto_recording: str | None) -> str:
	return "none" if not auto_recording or auto_recording == "No Recording" else auto_recording.lower()


def ensure_calendar_can_send_invites(calendar: str) -> None:
	"""A calendar that exists can still be unusable. Never authorised, its sync fails
	after the class is half made; with push off, nothing reaches Google and no
	learner is invited, silently."""
	doc = frappe.get_doc("Google Calendar", calendar)
	if not doc.get_password("refresh_token", raise_exception=False):
		frappe.throw(_("Authorise your Google Calendar to schedule classes."), GoogleCalendarMissingError)
	if not doc.push_to_google_calendar:
		frappe.throw(_("Turn on Push to Google Calendar to schedule classes."), GoogleCalendarMissingError)
