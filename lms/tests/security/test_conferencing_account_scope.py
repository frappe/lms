# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""A live class is scheduled on the batch's own Zoom or Google Meet account. A batch or a
class saved directly may name only the caller's own account, the batch's, or one the
caller can read anyway (a Moderator)."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import add_days, nowdate

from lms.lms.access.batch import can_use_conferencing_account
from lms.lms.doctype.lms_batch.lms_batch import schedule_live_class
from lms.lms.doctype.lms_live_class.lms_live_class import LMSLiveClass
from lms.lms.services.conferencing import ZoomService
from lms.lms.test_helpers import BaseTestUtils

LIVE_CLASS_MODULE = "lms.lms.doctype.lms_live_class.lms_live_class"
SERVICE_MODULE = "lms.lms.services.conferencing"


class TestConferencingAccountScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		hash = frappe.generate_hash(length=6)
		cls.jannat = cls._create_user(f"cas-jannat-{hash}@example.com", "Jannat", "Owner", ["Course Creator"])
		cls.ashley = cls._create_user(f"cas-ashley-{hash}@example.com", "Ashley", "Co", ["Course Creator"])
		cls.olivia = cls._create_user(f"cas-olivia-{hash}@example.com", "Olivia", "Other", ["Course Creator"])
		cls.outsider = cls._create_user(f"cas-out-{hash}@example.com", "Otto", "Out", ["Course Creator"])
		cls.evaluator = cls._create_user(f"cas-eval-{hash}@example.com", "Eva", "Eval", ["Batch Evaluator"])
		cls.moderator = cls._create_user(f"cas-mod-{hash}@example.com", "Mia", "Mod", ["Moderator"])
		cls._create_evaluator(cls.evaluator.name)

		course = cls._create_course(title=f"CAS Course {hash}", instructor=cls.jannat.name).name
		cls.batch = cls._create_batch(
			course=course, instructor=cls.jannat.name, title=f"CAS Batch {hash}", evaluator=cls.evaluator.name
		)
		cls.batch.append("instructors", {"instructor": cls.ashley.name})
		cls.batch.save()
		cls.batch = cls.batch.name
		cls.outsider_batch = cls._create_batch(
			course=course,
			instructor=cls.outsider.name,
			title=f"CAS Outsider Batch {hash}",
			evaluator=cls.evaluator.name,
		).name
		cls.jannat_batch = cls._create_batch(
			course=course,
			instructor=cls.jannat.name,
			title=f"CAS Jannat Batch {hash}",
			evaluator=cls.evaluator.name,
		).name

		cls.jannat_zoom = cls._account("LMS Zoom Settings", f"CAS Jannat Zoom {hash}", cls.jannat.name)
		cls.olivia_zoom = cls._account("LMS Zoom Settings", f"CAS Olivia Zoom {hash}", cls.olivia.name)
		cls.jannat_meet = cls._account("LMS Google Meet Settings", f"CAS Jannat Meet {hash}", cls.jannat.name)
		cls.olivia_meet = cls._account("LMS Google Meet Settings", f"CAS Olivia Meet {hash}", cls.olivia.name)
		frappe.db.set_value(
			"LMS Batch", cls.batch, {"zoom_account": cls.jannat_zoom, "google_meet_account": cls.jannat_meet}
		)

	@classmethod
	def _account(cls, doctype, account_name, member):
		account = {"doctype": doctype, "account_name": account_name, "member": member, "enabled": 1}
		if doctype == "LMS Zoom Settings":
			account.update({"account_id": "acc-id", "client_id": "client-id", "client_secret": "secret"})
		else:
			account["google_calendar"] = "test-calendar"
		# Made by Administrator, so the member gets no read through owning the record.
		frappe.get_doc(account).db_insert()
		return account_name

	def _schedule(self, batch, provider):
		"""The provider's HTTP calls and the class's calendar event are stubbed; the checks are not."""
		meeting = MagicMock(
			status_code=201, **{"json.return_value": {"join_url": "https://zoom.us/j/1", "id": "1"}}
		)
		frappe.db.set_value("LMS Batch", batch, "conferencing_provider", provider)
		with (
			patch.object(ZoomService, "get_access_token", return_value="test-token"),
			patch(f"{SERVICE_MODULE}.requests.post", return_value=meeting) as meeting_call,
			patch.object(LMSLiveClass, "create_calendar_event"),
			patch(f"{SERVICE_MODULE}.ensure_calendar_can_send_invites"),
			patch.object(ZoomService, "get_calendar", return_value="test-calendar"),
		):
			try:
				return schedule_live_class(
					batch=batch,
					title=f"{provider} Class",
					duration=30,
					date=add_days(nowdate(), 1),
					time="10:00:00",
					timezone="Asia/Kolkata",
				)
			finally:
				self.zoom_calls = meeting_call.call_count

	def account_of(self, live_class, provider):
		field = "zoom_account" if provider == "Zoom" else "google_meet_account"
		return frappe.db.get_value("LMS Live Class", live_class["name"], field)

	def test_a_co_instructor_schedules_on_the_batch_account_owned_by_another_instructor(self):
		frappe.set_user(self.ashley.name)
		self.assertEqual(self.account_of(self._schedule(self.batch, "Zoom"), "Zoom"), self.jannat_zoom)
		self.assertEqual(
			self.account_of(self._schedule(self.batch, "Google Meet"), "Google Meet"), self.jannat_meet
		)

	def test_only_instructors_schedule_classes(self):
		frappe.set_user(self.evaluator.name)
		with self.assertRaisesRegex(frappe.PermissionError, "Only the batch's instructors"):
			self._schedule(self.batch, "Zoom")
		self.assertEqual(self.zoom_calls, 0)

	def test_a_missing_account_and_a_refused_one_give_the_same_error(self):
		frappe.set_user(self.ashley.name)
		self.assertTrue(can_use_conferencing_account("LMS Zoom Settings", self.jannat_zoom, self.batch))
		for account in ("No Such Zoom Account", self.olivia_zoom):
			with self.subTest(account=account):
				self.assertFalse(can_use_conferencing_account("LMS Zoom Settings", account, self.batch))

	def test_a_live_class_saved_directly_cannot_name_another_members_account(self):
		frappe.set_user(self.ashley.name)
		live_class = frappe.get_doc(
			{
				"doctype": "LMS Live Class",
				"title": "Direct Class",
				"batch_name": self.batch,
				"date": add_days(nowdate(), 1),
				"time": "10:00:00",
				"duration": 30,
				"timezone": "Asia/Kolkata",
				"host": self.ashley.name,
				"conferencing_provider": "Zoom",
				"zoom_account": self.olivia_zoom,
			}
		)
		with patch.object(LMSLiveClass, "create_calendar_event"):
			with self.assertRaisesRegex(frappe.PermissionError, "this batch's live classes"):
				live_class.insert()

			live_class.zoom_account = self.jannat_zoom
			live_class.insert()

			live_class.zoom_account = self.olivia_zoom
			with self.assertRaises(frappe.PermissionError):
				live_class.save()

	def test_a_batch_cannot_be_given_another_members_account(self):
		frappe.set_user(self.ashley.name)
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.zoom_account = self.olivia_zoom
		with self.assertRaisesRegex(frappe.PermissionError, "You can't set this account on the batch"):
			batch.save()

	def test_a_moderator_can_set_any_account_on_a_batch(self):
		frappe.set_user(self.moderator.name)
		batch = frappe.get_doc("LMS Batch", self.batch)
		batch.zoom_account = self.olivia_zoom
		batch.save()

		self.assertEqual(self.account_of(self._schedule(self.batch, "Zoom"), "Zoom"), self.olivia_zoom)

	def test_a_batch_with_no_account_asks_for_one(self):
		frappe.set_user(self.ashley.name)
		frappe.db.set_value("LMS Batch", self.batch, "zoom_account", "")
		with self.assertRaisesRegex(frappe.ValidationError, "Please select a Zoom account"):
			self._schedule(self.batch, "Zoom")
		self.assertEqual(self.zoom_calls, 0)

	def test_each_account_is_checked_once_per_class(self):
		frappe.set_user(self.ashley.name)
		with patch(
			f"{LIVE_CLASS_MODULE}.can_use_conferencing_account", wraps=can_use_conferencing_account
		) as check:
			self._schedule(self.batch, "Zoom")
		self.assertEqual(check.call_count, 1)

	def test_the_attendance_job_loads_the_account_of_any_class(self):
		"""The token checks nothing: the scheduler fetches it for every class, with no batch."""
		frappe.set_user(self.ashley.name)
		token = MagicMock(**{"json.return_value": {"access_token": "test-token"}})
		with patch(f"{SERVICE_MODULE}.requests.post", return_value=token):
			self.assertEqual(ZoomService(self.olivia_zoom).get_access_token(), "test-token")
