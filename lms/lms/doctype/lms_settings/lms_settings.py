# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

from urllib.parse import urlsplit

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_url_to_list, validate_email_address, validate_url

from lms.lms.doctype.course_lesson.course_lesson import COMPLETION_ITEMS
from lms.lms.embeds import BUILTIN_EMBED_SERVICES, validate_url_pattern
from lms.lms.sidebar import validate_sidebar_items


class LMSSettings(Document):
	def validate(self):
		self.validate_google_settings()
		self.validate_signup()
		self.validate_contact_us_details()
		self.validate_livecode_url()
		self.validate_lesson_dwell_time()
		self.validate_passing_needs_completion()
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

	def validate_livecode_url(self):
		before = self.get_doc_before_save()
		if (self.livecode_url or "") == ((before and before.livecode_url) or ""):
			return
		# The server posts learners' code to this address, so the site administrator sets it.
		frappe.only_for("System Manager")

	def validate_lesson_dwell_time(self):
		if cint(self.lesson_dwell_time) < 1:
			frappe.throw(_("Lesson Dwell Time must be at least 1 second."))

	def validate_passing_needs_completion(self):
		for toggle, passing_toggle, _default in COMPLETION_ITEMS.values():
			if not cint(self.get(toggle)):
				self.set(passing_toggle, 0)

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
						get_url_to_list("Course Evaluator"),
						frappe.bold("Course Evaluator"),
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


@frappe.whitelist(methods=["POST"])
def check_payments_app():
	installed_apps = frappe.get_installed_apps()
	if "payments" not in installed_apps:
		return False
	else:
		filters = {
			"doctype_or_field": "DocField",
			"doc_type": "LMS Settings",
			"field_name": "payment_gateway",
		}
		if frappe.db.exists("Property Setter", filters):
			return True

		link_property = frappe.new_doc("Property Setter")
		link_property.update(filters)
		link_property.property = "fieldtype"
		link_property.value = "Link"
		link_property.save()

		options_property = frappe.new_doc("Property Setter")
		options_property.update(filters)
		options_property.property = "options"
		options_property.value = "Payment Gateway"
		options_property.save()

		return True
