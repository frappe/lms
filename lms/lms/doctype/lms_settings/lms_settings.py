# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.email.email_body import get_message_id
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import (
	cint,
	get_email_address,
	get_formatted_email,
	get_fullname,
	get_string_between,
	get_url_to_list,
	validate_email_address,
	validate_url,
)

from lms.lms.doctype.course_lesson.course_lesson import COMPLETION_ITEMS
from lms.lms.embeds import BUILTIN_EMBED_SERVICES, get_embed_config, validate_url_pattern
from lms.lms.files import attach_file_to_doc, has_message, prepare_inline_images
from lms.lms.pricing import get_primary_currency
from lms.lms.sidebar import validate_sidebar_items
from lms.lms.utils import guest_access_allowed

# What a guest needs to be sent to the login page when guest access is off.
GATE_FIELDS = ("allow_guest_access", "disable_pwa")
# Never a secret or an address: contact_us_email stays on the server (send_contact_us_email).
PUBLIC_FIELDS = (
	*GATE_FIELDS,
	"prevent_skipping_videos",
	"contact_us_url",
	"livecode_url",
	"allow_job_posting",
	"demo_data_present",
	"lesson_dwell_time",
	"enforce_video_completion",
	"enforce_quiz_completion",
	"enforce_assignment_completion",
	"track_video_watch_time",
)


class LMSSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_disabled_embed_service.lms_disabled_embed_service import (
			LMSDisabledEmbedService,
		)
		from lms.lms.doctype.lms_sidebar_item.lms_sidebar_item import LMSSidebarItem
		from lms.lms.doctype.lms_trusted_embed.lms_trusted_embed import LMSTrustedEmbed

		allow_guest_access: DF.Check
		allow_job_posting: DF.Check
		apply_gst: DF.Check
		batch_confirmation_template: DF.Link | None
		batches: DF.Check
		certification_template: DF.Link | None
		certifications: DF.Check
		certified_members: DF.Check
		contact_us_email: DF.Data | None
		contact_us_url: DF.Data | None
		courses: DF.Check
		custom_signup_content: DF.HTMLEditor | None
		default_currency: DF.Link | None
		default_home: DF.Check
		demo_data_present: DF.Check
		disable_pwa: DF.Check
		disable_signup: DF.Check
		disabled_embed_services: DF.Table[LMSDisabledEmbedService]
		enforce_assignment_completion: DF.Check
		enforce_assignment_passing: DF.Check
		enforce_open_ended_quiz_passing: DF.Check
		enforce_programming_exercise_completion: DF.Check
		enforce_programming_exercise_passing: DF.Check
		enforce_quiz_completion: DF.Check
		enforce_quiz_passing: DF.Check
		enforce_video_completion: DF.Check
		jobs: DF.Check
		lesson_dwell_time: DF.Int
		livecode_url: DF.Data | None
		mentor_request_creation: DF.Link | None
		mentor_request_status_update: DF.Link | None
		meta_description: DF.SmallText | None
		meta_image: DF.AttachImage | None
		meta_keywords: DF.SmallText | None
		notifications: DF.Check
		payment_gateway: DF.Data | None
		payment_reminder_template: DF.Link | None
		persona_captured: DF.Check
		prevent_skipping_videos: DF.Check
		programming_exercises: DF.Check
		send_calendar_invite_for_evaluations: DF.Check
		send_notification_for_published_batches: DF.Literal["", "Email", "In-app"]
		send_notification_for_published_courses: DF.Literal["", "Email", "In-app"]
		send_payment_reminders_for_batch: DF.Check
		send_payment_reminders_for_course: DF.Check
		show_assessments: DF.Check
		show_courses: DF.Check
		show_dashboard: DF.Check
		show_day_view: DF.Check
		show_discussions: DF.Check
		show_emails: DF.Check
		show_live_class: DF.Check
		show_students: DF.Check
		sidebar_items: DF.Table[LMSSidebarItem]
		statistics: DF.Check
		text_direction: DF.Literal["Auto", "Left to Right", "Right to Left"]
		track_video_watch_time: DF.Check
		trusted_embeds: DF.Table[LMSTrustedEmbed]
		unsplash_access_key: DF.Password | None
		user_category: DF.Check
	# end: auto-generated types

	def validate(self):
		self.validate_google_settings()
		self.validate_signup()
		self.validate_contact_us_details()
		self.validate_lesson_dwell_time()
		self.validate_passing_needs_completion()
		self.validate_video_completion_needs_tracking()
		self.validate_embed_settings()
		validate_sidebar_items(self)

	def validate_embed_settings(self):
		for row in self.disabled_embed_services:
			if row.service not in BUILTIN_EMBED_SERVICES:
				frappe.throw(_("Row {0}: {1} is not a built-in embed service").format(row.idx, row.service))

		seen = set()
		for row in self.trusted_embeds:
			row.title = (row.title or "").strip()
			row.url_pattern = (row.url_pattern or "").strip()
			validate_url_pattern(row.url_pattern)
			parts = urlsplit(row.url_pattern)
			key = parts._replace(netloc=parts.netloc.lower()).geturl()
			if key in seen:
				frappe.throw(_("Row {0}: {1} is already listed").format(row.idx, row.url_pattern))
			seen.add(key)

	def validate_lesson_dwell_time(self):
		if cint(self.lesson_dwell_time) < 1:
			frappe.throw(_("Lesson Dwell Time must be at least 1 second."))

	def validate_passing_needs_completion(self):
		for toggle, passing_toggle, _default in COMPLETION_ITEMS.values():
			if not cint(self.get(toggle)):
				self.set(passing_toggle, 0)

	def validate_video_completion_needs_tracking(self):
		# Completion is judged from the recorded watch time, so it lapses with tracking.
		if not cint(self.track_video_watch_time):
			self.enforce_video_completion = 0

	def validate_google_settings(self):
		if self.send_calendar_invite_for_evaluations:
			google_settings = frappe.get_single("Google Settings")

			if not google_settings.enable:
				frappe.throw(
					_("Enable Google API in Google Settings to send calendar invites for evaluations.")
				)

			if not google_settings.client_id or not google_settings.client_secret:
				frappe.throw(
					_(
						"Enter Client Id and Client Secret in Google Settings to send calendar invites for evaluations."
					)
				)

			calendars = frappe.db.count("Google Calendar")
			if not calendars:
				frappe.throw(
					_(
						"Please add <a href='{0}'>{1}</a> for <a href='{2}'>{3}</a> to send calendar invites for evaluations."
					).format(
						get_url_to_list("Google Calendar"),
						frappe.bold("Google Calendar"),
						get_url_to_list("Evaluator Schedule"),
						frappe.bold("Evaluator Schedule"),
					)
				)

	def validate_signup(self):
		if self.has_value_changed("disable_signup"):
			frappe.db.set_single_value("Website Settings", "disable_signup", self.disable_signup)

	def validate_contact_us_details(self):
		if self.contact_us_email and not validate_email_address(self.contact_us_email):
			frappe.throw(_("Please enter a valid Contact Us Email."))
		if self.contact_us_url and not validate_url(self.contact_us_url, True, ["http", "https"]):
			frappe.throw(_("Please enter a valid Contact Us URL."))


def link_payment_gateway() -> None:
	"""After migrate: with the payments app, LMS Settings' payment_gateway links to Payment Gateway."""
	if "payments" not in frappe.get_installed_apps():
		return
	filters = {"doctype_or_field": "DocField", "doc_type": "LMS Settings", "field_name": "payment_gateway"}
	if frappe.db.exists("Property Setter", filters):
		return
	for prop, value in (("fieldtype", "Link"), ("options", "Payment Gateway")):
		frappe.get_doc({"doctype": "Property Setter", **filters, "property": prop, "value": value}).insert()


# nosemgrep: security.guest-whitelisted-method - safe fields every visitor needs; guests get only GATE_FIELDS when guest access is off
@frappe.whitelist(allow_guest=True, methods=["GET"])
@frappe.read_only()
@rate_limit(limit=3000, seconds=60 * 60)
def get_public_settings() -> dict:
	"""The LMS Settings every visitor needs: feature switches, completion rules, currency, embeds. No secrets or addresses."""
	if not guest_access_allowed():
		return {field: frappe.get_cached_value("LMS Settings", None, field) for field in GATE_FIELDS}

	settings = {field: frappe.get_cached_value("LMS Settings", None, field) for field in PUBLIC_FIELDS}
	settings["has_contact_email"] = bool(frappe.get_cached_value("LMS Settings", None, "contact_us_email"))
	settings["is_payments_app_installed"] = "payments" in frappe.get_installed_apps()
	settings["primary_currency"] = get_primary_currency()
	settings["embeds"] = get_embed_config()
	return settings


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def send_contact_us_email(subject: str, content: str) -> str:
	"""Email the address configured in LMS Settings, images and all.

	The recipient is read here rather than taken from the request, which is what
	the browser's old call to frappe.core.doctype.communication.email.make did.
	"""
	if not isinstance(subject, str) or not isinstance(content, str):
		frappe.throw(_("Subject and message must both be text."))

	if not subject.strip():
		frappe.throw(_("Please add a subject."))

	if not has_message(content):
		frappe.throw(_("Please write a message."))

	recipient = frappe.db.get_single_value("LMS Settings", "contact_us_email")
	if not recipient:
		frappe.throw(_("This site has no contact address. Ask a moderator to set one in LMS Settings."))

	subject = subject.strip()
	message_id = get_string_between("<", get_message_id(), ">")
	# Every field that decides where this goes is set here, not accepted from the request.
	# nosemgrep: lms-unjustified-ignore-permissions - a student holds no create permission on Communication
	communication = frappe.get_doc(
		{
			"doctype": "Communication",
			"communication_type": "Communication",
			"communication_medium": "Email",
			"subject": subject,
			"content": content,
			"sender": get_email_address(),
			"sender_full_name": get_fullname(frappe.session.user),
			"recipients": recipient,
			"sent_or_received": "Sent",
			# Without it a reply cannot be threaded back to this record.
			"message_id": message_id,
		}
	).insert(ignore_permissions=True)

	# Built from the stored copy, which Communication sanitizes on save, rather
	# than from the request. The record keeps its `src` URLs, so it still
	# renders in Desk once the files below are attached to it; only the outgoing
	# message carries `embed`. Same split as Helpdesk's HD Ticket.
	body, inline_images = prepare_inline_images(communication.content)
	for image in inline_images:
		attach_file_to_doc(image["filename"], "Communication", communication.name)

	frappe.sendmail(
		recipients=[recipient],
		sender=get_formatted_email(frappe.session.user),
		subject=subject,
		content=body,
		inline_images=inline_images,
		communication=communication.name,
		message_id=message_id,
	)
	return communication.name


@frappe.whitelist(methods=["GET"])
def get_system_preferences() -> dict:
	"""The site language, time zone and the time zones to choose from."""
	from frappe.core.doctype.user.user import get_timezones

	return {
		"language": frappe.db.get_single_value("System Settings", "language"),
		"time_zone": frappe.db.get_single_value("System Settings", "time_zone"),
		"timezones": get_timezones().get("timezones", []),
	}


@frappe.whitelist(methods=["POST"])
def set_system_preferences(language: str | None = None, time_zone: str | None = None) -> None:
	"""Set the site language and time zone, for System Managers."""
	from frappe.core.doctype.user.user import get_timezones

	frappe.only_for("System Manager")

	if language:
		if not frappe.db.exists("Language", language):
			frappe.throw(_("{0} is not a valid language").format(language))
		frappe.db.set_single_value("System Settings", "language", language)

	if time_zone:
		if time_zone not in get_timezones().get("timezones", []):
			frappe.throw(_("{0} is not a valid timezone").format(time_zone))
		frappe.db.set_single_value("System Settings", "time_zone", time_zone)

	frappe.clear_cache()
