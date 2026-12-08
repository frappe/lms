# Copyright (c) 2021, FOSS United and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.doctype.lms_settings.lms_settings import GATE_FIELDS, get_public_settings


class TestSidebarItemSchema(IntegrationTestCase):
	def test_the_row_carries_the_fields_the_sidebar_page_writes(self):
		meta = frappe.get_meta("LMS Sidebar Item")
		for fieldname in (
			"name1",
			"is_standard",
			"item_type",
			"hidden",
			"url",
			"open_in_new_window",
			"web_page",
			"icon",
		):
			self.assertTrue(meta.has_field(fieldname), f"missing field: {fieldname}")


# Passing without completion gates nothing, so the settings never store it.
# Added on fix/course-progress-enforcement (no PR yet).
class TestPassingNeedsCompletion(IntegrationTestCase):
	def test_turning_completion_off_turns_its_passing_off(self):
		settings = frappe.get_single("LMS Settings")
		settings.update(
			{
				"enforce_quiz_completion": 0,
				"enforce_quiz_passing": 1,
				"enforce_open_ended_quiz_passing": 1,
				"enforce_assignment_completion": 1,
				"enforce_assignment_passing": 1,
			}
		)
		settings.validate_passing_needs_completion()
		self.assertEqual(settings.enforce_quiz_passing, 0)
		self.assertEqual(settings.enforce_open_ended_quiz_passing, 0)
		self.assertEqual(settings.enforce_assignment_passing, 1)


class TestVideoCompletionNeedsTracking(IntegrationTestCase):
	def test_turning_tracking_off_turns_video_completion_off(self):
		settings = frappe.get_single("LMS Settings")
		settings.update({"track_video_watch_time": 0, "enforce_video_completion": 1})
		settings.validate_video_completion_needs_tracking()
		self.assertEqual(settings.enforce_video_completion, 0)


class TestPublicSettings(IntegrationTestCase):
	def set(self, **values):
		for field, value in values.items():
			frappe.db.set_single_value("LMS Settings", field, value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")
		self.addCleanup(frappe.clear_document_cache, "LMS Settings", "LMS Settings")

	def test_the_contact_address_never_leaves_the_server(self):
		"""E-10"""
		self.set(contact_us_email="help@example.com", allow_guest_access=1)
		settings = get_public_settings()
		self.assertNotIn("contact_us_email", settings)
		self.assertTrue(settings["has_contact_email"])

	def test_a_guest_gets_only_the_gate_when_guest_access_is_off(self):
		self.set(allow_guest_access=0, livecode_url="https://code.example.com")
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertEqual(set(get_public_settings()), set(GATE_FIELDS))
