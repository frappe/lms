# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""Learners read their notifications through Learning, which names senders by username."""

import frappe
import frappe.client
from frappe.desk.doctype.notification_log.notification_log import get_notification_logs, mark_as_read

from lms.lms import api
from lms.lms.test_helpers import BaseTestUtils


class TestNotificationLogScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.sender, cls.learner, cls.staff = (
			cls._create_user(f"nl-{label}-{hash}@example.com", "Nl", label, [role]).name
			for label, role in (
				("sender", "LMS Student"),
				("learner", "LMS Student"),
				("staff", "Course Creator"),
			)
		)
		cls.logs = {
			user: frappe.get_doc(
				{"doctype": "Notification Log", "subject": "Hi", "for_user": user, "from_user": cls.sender}
			)
			.insert()
			.name
			for user in (cls.learner, cls.staff)
		}

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def test_a_learner_reads_notifications_only_through_learning(self):
		frappe.set_user(self.learner)
		log = self.logs[self.learner]
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get("Notification Log", log)
		self.assertFalse(frappe.client.get_list("Notification Log", fields=["from_user", "owner"]))
		self.assertFalse(get_notification_logs()["notification_logs"])

		self.assertEqual([row.name for row in api.get_notifications()], [log])
		self.assertEqual(api.get_unread_notification_count(), 1)
		mark_as_read(log)
		self.assertEqual(api.get_unread_notification_count(), 0)

	def test_staff_still_read_their_own_logs(self):
		frappe.set_user(self.staff)
		self.assertEqual(frappe.client.get("Notification Log", self.logs[self.staff])["for_user"], self.staff)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get("Notification Log", self.logs[self.learner])
		listed = frappe.client.get_list("Notification Log")
		self.assertEqual([row.name for row in listed], [self.logs[self.staff]])
