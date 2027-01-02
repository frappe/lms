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

from lms.lms.embeds import BUILTIN_EMBED_SERVICES, get_embed_config, validate_url_pattern
from lms.lms.files import attach_file_to_doc, has_message, prepare_inline_images
from lms.lms.learner_methods import allow_learners
from lms.lms.lessons.completion import COMPLETION_ITEMS
from lms.lms.pricing import get_primary_currency
from lms.lms.sidebar import standard_names, unique_name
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

# Home is the SPA's landing route; switching it off leaves a signed-in user with
# no way back. The form disables that switch and validate() is the boundary.
LOCKED_VISIBLE = frozenset({"home"})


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
		demo_data_present: DF.Check
		disable_pwa: DF.Check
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

	def validate(self) -> None:
		self.validate_google_settings()
		self.validate_contact_us_details()
		self.validate_livecode_url()
		self.validate_lesson_dwell_time()
		self.validate_passing_needs_completion()
		self.validate_video_completion_needs_tracking()
		self.validate_embed_settings()
		validate_sidebar_items(self)

	def validate_embed_settings(self) -> None:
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

	def validate_livecode_url(self) -> None:
		before = self.get_doc_before_save()
		if (self.livecode_url or "") == ((before and before.livecode_url) or ""):
			return
		# A server address, like the site's other ones: the site administrator sets it.
		frappe.only_for("System Manager")

	def validate_lesson_dwell_time(self) -> None:
		if cint(self.lesson_dwell_time) < 1:
			frappe.throw(_("Lesson Dwell Time must be at least 1 second."))

	def validate_passing_needs_completion(self) -> None:
		for toggle, passing_toggle, _default in COMPLETION_ITEMS.values():
			if not cint(self.get(toggle)):
				self.set(passing_toggle, 0)

	def validate_video_completion_needs_tracking(self) -> None:
		# Completion is judged from the recorded watch time, so it lapses with tracking.
		if not cint(self.track_video_watch_time):
			self.enforce_video_completion = 0

	def validate_google_settings(self) -> None:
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

	def validate_contact_us_details(self) -> None:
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
@rate_limit(limit=20000, seconds=60 * 60, user_based=True)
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


@rate_limit(limit=5, seconds=24 * 60 * 60, user_based=True)
def count_contact_message() -> None:
	"""Refuse a user's 6th message to the contact address in a day."""


@allow_learners
@frappe.whitelist(methods=["POST"])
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

	count_contact_message()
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


@frappe.whitelist(methods=["GET"])
def get_disable_signup() -> bool:
	"""Whether Website Settings, which the login page reads, disables sign-up."""
	frappe.has_permission("LMS Settings", "read", throw=True)
	return bool(frappe.db.get_single_value("Website Settings", "disable_signup"))


@frappe.whitelist(methods=["POST"])
def set_disable_signup(disabled: bool) -> None:
	"""Set it in Website Settings, for whoever may edit LMS Settings."""
	frappe.has_permission("LMS Settings", "write", throw=True)
	# Not a save: that checks every other field, and can refuse or change one this user may not see.
	frappe.db.set_single_value("Website Settings", "disable_signup", cint(disabled))


def validate_sidebar_items(settings: "LMSSettings") -> None:
	if settings.has_value_changed("sidebar_items"):
		renumber_sidebar_items(settings)
	fill_in_missing_ids(settings)
	do_not_allow_to_delete_standard_sidebar_items(settings)
	validate_sidebar_item_targets(settings)


def renumber_sidebar_items(settings: "LMSSettings") -> None:
	"""Reordering assigns a new position in the python list, not a new idx on
	the row; without this, db_update() below writes each row back at the idx
	it already had and the reorder is silently lost on reload."""
	for position, row in enumerate(settings.sidebar_items, 1):
		row.idx = position


def fill_in_missing_ids(settings: "LMSSettings") -> None:
	"""A row added from the desk carries no id. Give it one from what it points
	at, so every row is addressable and the uniqueness check below has something
	to compare."""
	taken = {row.name1 for row in settings.sidebar_items if row.name1}
	for row in settings.sidebar_items:
		if row.name1:
			continue
		row.name1 = unique_name(row.web_page or row.title or row.item_type, taken)
		taken.add(row.name1)


def do_not_allow_to_delete_standard_sidebar_items(settings: "LMSSettings") -> None:
	"""CRM's algorithm, from fcrm_settings.do_not_allow_to_delete_if_standard:
	diff the name1s of standard rows across the save and refuse if any went.
	Reorder, hide and edit do not trip it; deletion does."""
	if settings.is_new() or not settings.has_value_changed("sidebar_items"):
		return

	before = settings.get_doc_before_save()
	if not before:
		return

	old = {row.name1 for row in before.get("sidebar_items") if row.is_standard}
	new = {row.name1 for row in settings.sidebar_items if row.is_standard}
	deleted = (old - new) & standard_names()
	if deleted:
		frappe.throw(
			_("Cannot delete the built-in sidebar links {0}. Switch them off instead.").format(
				frappe.bold(", ".join(sorted(deleted)))
			)
		)


def validate_sidebar_item_targets(settings: "LMSSettings") -> None:
	known = standard_names()
	seen = set()

	for row in settings.sidebar_items:
		if row.name1 in seen:
			frappe.throw(
				_(
					"Sidebar row {0}: the id {1} is already used by another row. Give this one another name."
				).format(row.idx, frappe.bold(row.name1))
			)
		seen.add(row.name1)

		if row.name1 in LOCKED_VISIBLE and cint(row.hidden):
			frappe.throw(
				_("Sidebar row {0}: Home cannot be switched off. It is the page the app opens on.").format(
					row.idx
				)
			)

		# `icon.mandatory_depends_on` is enforced by frappe's form layout
		# (public/js/frappe/form/layout.js) and by nothing in Python, so any
		# write that does not go through the desk form -- `update_sidebar_item`
		# among them -- stored a row with no icon at all. Develop's `reqd` flag
		# rejected that at insert.
		if row.item_type and row.item_type != "Built-in" and not row.icon:
			frappe.throw(_("Sidebar row {0}: choose an icon for this link.").format(row.idx))

		validate_sidebar_row_type(row, known)


def validate_sidebar_row_type(row: Document | frappe._dict, known: set[str]) -> None:
	if row.item_type == "Built-in":
		if row.name1 not in known:
			frappe.throw(
				_("Sidebar row {0}: {1} is not a built-in link. Choose another type for it.").format(
					row.idx, frappe.bold(row.name1)
				)
			)
	elif row.item_type == "Web Page":
		if not row.web_page:
			frappe.throw(_("Sidebar row {0}: choose the web page this link opens.").format(row.idx))
	elif row.item_type == "Route":
		validate_sidebar_route(row)
	elif row.item_type == "External":
		validate_sidebar_url(row)


def validate_sidebar_route(row: Document | frappe._dict) -> None:
	if not row.route:
		frappe.throw(
			_("Sidebar row {0}: enter the path this link opens, for example /handbook.").format(row.idx)
		)
	# A path, not a URL. "//host" and "/\\host" are scheme-relative URLs the
	# browser sends off-site, which is exactly what a Route row must not do.
	if not row.route.startswith("/") or row.route[1:2] in ("/", "\\"):
		frappe.throw(
			_(
				"Sidebar row {0}: the path must begin with a single / and stay on this site. Use an External link to leave it."
			).format(row.idx)
		)


def validate_sidebar_url(row: Document | frappe._dict) -> None:
	if not row.url:
		frappe.throw(_("Sidebar row {0}: enter the address this link opens.").format(row.idx))
	if not validate_url(row.url, valid_schemes=["http", "https"]):
		frappe.throw(_("Sidebar row {0}: the address must begin with http:// or https://.").format(row.idx))
