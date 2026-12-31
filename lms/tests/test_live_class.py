# Copyright (c) 2023, Frappe and Contributors
# See license.txt

from datetime import timedelta
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import frappe
import frappe.client
from frappe import _
from frappe.utils import add_days, get_datetime, get_system_timezone, nowdate

from lms.lms.batches.management import schedule_live_class
from lms.lms.home.lists import get_admin_live_classes, get_my_live_classes
from lms.lms.live_classes.classes import get_batch_live_classes, start_live_class
from lms.lms.live_classes.reminders import send_live_class_reminder
from lms.lms.schedule_utils import class_has_ended, now_in
from lms.lms.services.conferencing import ZoomService
from lms.tests.test_helpers import BaseTestUtils

GOOGLE_CALENDAR_MODULE = "frappe.integrations.doctype.google_calendar.google_calendar"
ZOOM_REQUESTS = "lms.lms.services.conferencing.requests"


class TestLMSLiveClass(BaseTestUtils):
	"""Tests for LMS Live Class including Google Meet integration."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()

		# Mock get_google_calendar_object to prevent Frappe's Event hooks
		# from calling the real Google Calendar API (no OAuth tokens in CI).
		mock_api = MagicMock()
		mock_api.events.return_value.insert.return_value.execute.return_value = {
			"id": "test-gcal-event-id",
			"hangoutLink": "https://meet.google.com/test-link",
			"status": "confirmed",
		}
		mock_api.events.return_value.update.return_value.execute.return_value = {
			"id": "test-gcal-event-id",
			"hangoutLink": "https://meet.google.com/test-link",
		}
		mock_api.events.return_value.patch.return_value.execute.return_value = {}
		mock_api.events.return_value.delete.return_value.execute.return_value = None

		cls.mock_api = mock_api
		gcal_patcher = patch(
			f"{GOOGLE_CALENDAR_MODULE}.get_google_calendar_object",
			return_value=(mock_api, MagicMock(google_calendar_id="test-calendar-id")),
		)
		gcal_patcher.start()
		cls.addClassCleanup(gcal_patcher.stop)

		cls.admin = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor", "LMS Evaluator"]
		)
		cls.course = cls._create_course()
		cls._create_evaluator()
		cls.batch = cls._create_batch(cls.course.name)
		cls._setup_google_meet()

	@classmethod
	def _setup_google_meet(cls):
		"""Create Google Calendar and Google Meet Settings for testing."""
		google_settings = frappe.get_doc("Google Settings")
		google_settings.enable = 1
		google_settings.client_id = "test-client-id"
		google_settings.client_secret = "test-client-secret"
		google_settings.save()

		calendar = frappe.get_doc(
			{
				"doctype": "Google Calendar",
				"calendar_name": f"Test GCal {frappe.generate_hash(length=6)}",
				"user": "Administrator",
				"google_account": "test@gmail.com",
				"refresh_token": "test-refresh-token",
				"push_to_google_calendar": 1,
			}
		)
		calendar.insert()
		cls.google_calendar = calendar

		cls.google_meet_settings = frappe.get_doc(
			{
				"doctype": "LMS Google Meet Settings",
				"account_name": f"Test Meet {frappe.generate_hash(length=6)}",
				"member": "Administrator",
				"google_calendar": cls.google_calendar.name,
				"enabled": 1,
			}
		)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture setup
		cls.google_meet_settings.insert(ignore_permissions=True)

	def setUp(self):
		super().setUp()
		self.batch.reload()
		self.google_meet_settings.reload()

	def _create_live_class(self, provider="Google Meet", **kwargs):
		"""Helper to create a live class for testing."""
		data = {
			"doctype": "LMS Live Class",
			"title": f"Test Class {frappe.generate_hash(length=6)}",
			"host": "Administrator",
			"date": add_days(nowdate(), 1),
			"time": "10:00:00",
			"duration": 60,
			"timezone": "Asia/Kolkata",
			"batch_name": self.batch.name,
			"conferencing_provider": provider,
		}
		if provider == "Google Meet":
			data["google_meet_account"] = self.google_meet_settings.name
		data.update(kwargs)

		live_class = frappe.get_doc(data)
		live_class.insert()
		return live_class

	# --- T9: Unit tests for Google Meet live class creation ---

	def test_google_meet_live_class_creates_event(self):
		"""Creating a Google Meet live class should create a linked Frappe Event."""
		live_class = self._create_live_class()
		live_class.reload()

		self.assertTrue(live_class.event)
		self.assertTrue(frappe.db.exists("Event", live_class.event))

		event = frappe.get_doc("Event", live_class.event)
		self.assertEqual(event.sync_with_google_calendar, 1)
		self.assertEqual(event.add_video_conferencing, 1)
		self.assertEqual(event.google_calendar, self.google_calendar.name)
		self.assertIn("10:00", str(event.starts_on))
		self.assertIn("11:00", str(event.ends_on))

	def test_a_class_cannot_be_linked_to_a_foreign_event(self):
		live_class = self._create_live_class()
		foreign = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "Someone else's",
				"event_type": "Private",
				"starts_on": f"{add_days(nowdate(), 2)} 10:00:00",
			}
		).insert()
		live_class.reload()
		live_class.event = foreign.name
		self.assertRaises(frappe.ValidationError, live_class.save)
		self.assertEqual(frappe.db.get_value("Event", foreign.name, "subject"), "Someone else's")

	# --- #2800: no learner sees another on the shared invite ---

	def _zoom_account(self):
		return (
			frappe.get_doc(
				{
					"doctype": "LMS Zoom Settings",
					"account_name": f"Live Class Test Zoom {frappe.generate_hash(length=6)}",
					"account_id": "test-account",
					"client_id": "test-client",
					"client_secret": "test-secret",
					"member": "Administrator",
					"enabled": 1,
				}
			)
			.insert()
			.name
		)

	def _only_the_fixture_calendar(self):
		others = frappe.get_all(
			"Google Calendar", {"enable": 1, "name": ["!=", self.google_calendar.name]}, pluck="name"
		)
		for name in others:
			frappe.db.set_value("Google Calendar", name, "enable", 0)
		self.addCleanup(lambda: [frappe.db.set_value("Google Calendar", n, "enable", 1) for n in others])

	def _student(self):
		email = f"live-class-student-{frappe.generate_hash(length=6)}@example.com"
		self._create_user(email, "Live", "Student", ["LMS Student"])
		return email

	def _event_guests(self, live_class):
		return frappe.get_all(
			"Event Participants", {"parent": live_class.event, "parenttype": "Event"}, pluck="email"
		)

	def _schedule(self, provider: str, account: str, title: str = "Scheduled class"):
		"""schedule_live_class on the fixture batch, set to `provider` and `account`."""
		field = "zoom_account" if provider == "Zoom" else "google_meet_account"
		frappe.db.set_value("LMS Batch", self.batch.name, {"conferencing_provider": provider, field: account})
		return schedule_live_class(
			batch=self.batch.name,
			title=title,
			duration=30,
			date=add_days(nowdate(), 1),
			time="10:00:00",
			timezone="Asia/Kolkata",
		)

	def test_a_zoom_meeting_is_deleted_when_its_class_fails_to_save(self):
		from lms.lms.doctype.lms_live_class.lms_live_class import LMSLiveClass

		self._only_the_fixture_calendar()
		meeting = MagicMock(status_code=201, **{"json.return_value": {"id": 4242}})
		with (
			patch.object(ZoomService, "get_access_token", return_value="test-token"),
			patch(f"{ZOOM_REQUESTS}.post", return_value=meeting),
			patch(f"{ZOOM_REQUESTS}.delete") as delete_call,
			patch.object(
				LMSLiveClass,
				"create_calendar_event",
				side_effect=frappe.ValidationError("Google Calendar is not authorised"),
			),
		):
			with self.assertRaises(frappe.ValidationError):
				self._schedule("Zoom", self._zoom_account())
		self.assertIn("/meetings/4242", delete_call.call_args.args[0])

	def test_learners_are_invited_only_after_the_guest_list_is_hidden(self):
		student = self._student()
		self._create_batch_enrollment(student, self.batch.name)
		guests_when_hidden = []

		def capture_guests(**kwargs):
			# The mock gives every event one Google id, so read this test's event:
			# the newest one.
			event = frappe.get_all("Event", order_by="creation desc", limit=1, pluck="name")[0]
			guests_when_hidden.extend(frappe.get_all("Event Participants", {"parent": event}, pluck="email"))
			return MagicMock()

		patch_call = self.mock_api.events.return_value.patch
		patch_call.reset_mock()
		patch_call.side_effect = capture_guests
		self.addCleanup(setattr, patch_call, "side_effect", None)

		live_class = self._create_live_class()
		live_class.reload()

		self.assertEqual(
			patch_call.call_args.kwargs["body"],
			{"guestsCanSeeOtherGuests": False, "guestsCanInviteOthers": False},
		)
		self.assertNotIn(student, guests_when_hidden)
		self.assertIn(student, self._event_guests(live_class))

	def test_learners_stay_off_the_invite_when_the_guest_list_cannot_be_hidden(self):
		student = self._student()
		self._create_batch_enrollment(student, self.batch.name)
		patch_call = self.mock_api.events.return_value.patch
		patch_call.side_effect = Exception("Google said no")
		self.addCleanup(setattr, patch_call, "side_effect", None)

		live_class = self._create_live_class()
		live_class.reload()

		self.assertTrue(live_class.event)
		self.assertNotIn(student, self._event_guests(live_class))

	def _fail_hiding_the_guest_list(self):
		patch_call = self.mock_api.events.return_value.patch
		patch_call.side_effect = Exception("Google said no")
		self.addCleanup(setattr, patch_call, "side_effect", None)
		return patch_call

	def _invite_state(self, live_class):
		return frappe.db.get_value(
			"LMS Live Class", live_class.name, ["invite_status", "invite_attempts"], as_dict=True
		)

	def test_learners_are_invited_on_a_retry_once_google_recovers(self):
		from lms.lms.live_classes.invites import retry_pending_invites

		student = self._student()
		self._create_batch_enrollment(student, self.batch.name)
		patch_call = self._fail_hiding_the_guest_list()

		live_class = self._create_live_class()
		live_class.reload()
		self.assertEqual(self._invite_state(live_class), {"invite_status": "Retrying", "invite_attempts": 1})

		patch_call.side_effect = None
		retry_pending_invites()

		self.assertIn(student, self._event_guests(live_class))
		self.assertEqual(self._invite_state(live_class), {"invite_status": "", "invite_attempts": 0})

	def test_a_learner_enrolling_while_google_fails_still_enrolls_quietly(self):
		live_class = self._create_live_class()
		live_class.reload()
		update_call = self.mock_api.events.return_value.update
		update_call.return_value.execute.side_effect = Exception("Google is down")
		self.addCleanup(setattr, update_call.return_value.execute, "side_effect", None)
		frappe.local.message_log = []

		student = self._student()
		enrollment = self._create_batch_enrollment(student, self.batch.name)

		self.assertTrue(frappe.db.exists("LMS Batch Enrollment", enrollment.name))
		self.assertEqual(frappe.local.message_log, [])

	def test_a_learner_removed_from_the_batch_leaves_its_invites(self):
		student = self._student()
		enrollment = self._create_batch_enrollment(student, self.batch.name)
		live_class = self._create_live_class()
		live_class.reload()
		self.assertIn(student, self._event_guests(live_class))

		# The event lists every guest's email, so it is not the learner's to read.
		event = frappe.get_doc("Event", live_class.event)
		self.assertFalse(frappe.has_permission("Event", "read", event, user=student))
		frappe.set_user(student)
		self.assertNotIn(event.name, frappe.get_list("Event", pluck="name"))
		frappe.set_user("Administrator")

		frappe.delete_doc("LMS Batch Enrollment", enrollment.name)
		self.assertNotIn(student, self._event_guests(live_class))

	def test_a_class_is_not_scheduled_twice(self):
		self._schedule("Google Meet", self.google_meet_settings.name, "Once")
		with self.assertRaisesRegex(frappe.ValidationError, "already scheduled"):
			self._schedule("Google Meet", self.google_meet_settings.name, "Once")

	def test_a_class_with_attendance_is_deleted_while_google_is_down(self):
		live_class = self._create_live_class()
		live_class.reload()
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture setup
		frappe.get_doc(
			{
				"doctype": "LMS Live Class Participant",
				"live_class": live_class.name,
				"member": self._student(),
				"joined_at": nowdate(),
				"left_at": nowdate(),
				"duration": 1,
			}
		).insert(ignore_permissions=True)
		google = "lms.lms.evaluations.meetings.delete_event_from_google_calendar"
		with patch(google, side_effect=Exception("Google is down")):
			frappe.delete_doc("LMS Live Class", live_class.name)
		self.assertFalse(frappe.db.exists("Event", live_class.event))

	def test_a_class_ends_in_its_own_timezone(self):
		ends = now_in("Pacific/Honolulu") + timedelta(minutes=30)
		live_class = frappe._dict(
			date=ends.date(), time=ends.strftime("%H:%M:%S"), duration=0, timezone="Pacific/Honolulu"
		)
		self.assertFalse(class_has_ended(live_class))

	def test_attendance_is_recorded_past_a_class_zoom_refuses(self):
		"""E-6: the first class Zoom refused, one not held yet say, stopped the hourly job."""
		from lms.lms.live_classes.attendance import update_attendance

		zoom = self._zoom_account()
		yesterday = add_days(nowdate(), -1)
		refused = self._create_live_class(provider="Zoom", zoom_account=zoom, uuid="refused", date=yesterday)
		held = self._create_live_class(provider="Zoom", zoom_account=zoom, uuid="held", date=yesterday)
		learner = self._create_user_with_other_email("Attendee", ["LMS Student"])

		def participants(service, uuid):
			if uuid == "refused":
				frappe.throw(_("Meeting has not ended"))
			joined = f"{yesterday}T10:00:00Z"
			return [{"user_email": learner.email, "join_time": joined, "leave_time": joined, "duration": 600}]

		with (
			patch.object(ZoomService, "get_participants", autospec=True, side_effect=participants),
			patch(f"{self.REMINDER_MODULE}.frappe.log_error") as log_error,
		):
			update_attendance()

		self.assertEqual(frappe.db.get_value("LMS Live Class", held.name, "attendees"), 1)
		self.assertEqual(
			frappe.db.get_value("LMS Live Class Participant", {"live_class": held.name}, "member"),
			learner.name,
		)
		utc = get_datetime(f"{yesterday} 10:00:00").replace(tzinfo=ZoneInfo("UTC"))
		self.assertEqual(
			frappe.db.get_value("LMS Live Class Participant", {"live_class": held.name}, "joined_at"),
			utc.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None),
		)
		self.assertFalse(frappe.db.get_value("LMS Live Class", refused.name, "attendees"))
		log_error.assert_called_once()

	def test_a_google_meet_account_needs_its_members_own_calendar(self):
		"""D1-5: classes on the account are sent with the calendar's Google sign-in."""
		evaluator = self._create_user_with_other_email("Meet", ["LMS Evaluator"]).name
		account = frappe.get_doc(
			{
				"doctype": "LMS Google Meet Settings",
				"account_name": f"Borrowed {frappe.generate_hash(length=6)}",
				"member": evaluator,
				"google_calendar": self.google_calendar.name,
				"enabled": 1,
			}
		)
		frappe.set_user(evaluator)

		with self.assertRaisesRegex(frappe.PermissionError, "belongs to the account's member"):
			account.insert()

	# --- Reminders: a class for later today is reminded at once, and the daily run reminds nobody twice ---

	REMINDER_MODULE = "lms.lms.live_classes.reminders"

	def _enrol_learner(self):
		student = self._create_user("same-day-learner@example.com", "Same", "Day", ["LMS Student"])
		self._create_batch_enrollment(student.name, self.batch.name)
		return student.name

	def _reminded(self, send_mail):
		return [call.args[1].member for call in send_mail.call_args_list]

	def _create_with(self, **kwargs):
		with patch(f"{self.REMINDER_MODULE}.send_mail") as send_mail:
			live_class = self._create_live_class(**kwargs)
		return live_class, send_mail

	def _run_daily(self):
		with patch(f"{self.REMINDER_MODULE}.send_mail") as send_mail:
			send_live_class_reminder()
		return send_mail

	def test_daily_run_reminds_each_learner_once(self):
		student = self._enrol_learner()
		self._create_with(date=nowdate(), time="00:00:01")
		self.assertIn(student, self._reminded(self._run_daily()))
		self.assertNotIn(student, self._reminded(self._run_daily()))


START_URL = "https://zoom.us/s/123?zak=host-only"
JOIN_URL = "https://zoom.us/j/123"


class TestLiveClassLinks(BaseTestUtils):
	"""D1-3: the start link opens the class as its host, so it is for the batch's staff alone."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", "LMS Instructor")
		cls.evaluator = cls._user("Evaluator", "LMS Evaluator")
		cls.student = cls._user("Student")
		cls.creator = cls._user("Creator", "LMS Instructor")
		cls.outsider = cls._user("Outsider")
		course = cls._course_with_lessons(cls.instructor).name
		batch = cls._create_batch(course, cls.instructor, f"Links {frappe.generate_hash(length=6)}", None)
		cls.batch = batch.name
		for member in (cls.student, cls.creator):
			cls._create_batch_enrollment(member, cls.batch)
		live_class = frappe.get_doc(
			{
				"doctype": "LMS Live Class",
				"title": "Linked Class",
				"batch_name": cls.batch,
				"host": cls.instructor,
				"date": add_days(nowdate(), 1),
				"time": "10:00:00",
				"duration": 60,
				"timezone": "Asia/Kolkata",
				"conferencing_provider": "Zoom",
				"start_url": START_URL,
				"join_url": JOIN_URL,
			}
		)
		live_class.db_insert()
		cls.live_class = live_class.name

	def test_learners_get_the_join_link_and_never_the_start_link(self):
		for user in (self.student, self.creator):
			frappe.set_user(user)
			with self.subTest(user=user):
				mine = [row for row in get_my_live_classes() if row.name == self.live_class]
				self.assertEqual((mine[0].join_url, mine[0].start_url), (JOIN_URL, None))
				self.assertFalse(mine[0].can_start)
				rows = get_batch_live_classes({"batch_name": self.batch})
				self.assertNotIn(START_URL, str(rows))
				self.assertFalse({"owner", "modified_by", "host"} & set(rows[0]))
				try:
					document = frappe.client.get("LMS Live Class", self.live_class)
				except frappe.PermissionError:
					document = {}
				self.assertNotIn(START_URL, str(document))
				self.assertRaises(frappe.PermissionError, start_live_class, self.live_class)
		frappe.set_user(self.outsider)
		self.assertEqual(get_batch_live_classes({"batch_name": self.batch}), [])

	def test_a_grader_reads_the_class_but_only_a_conductor_starts_it(self):
		grader = self._user("Class Grader", "LMS Evaluator")
		conductor = self._user("Class Conductor", "LMS Instructor")
		course = self._course_with_lessons(self.instructor).name
		batch = self._create_batch(
			course, self.instructor, f"Grading {frappe.generate_hash(length=6)}", grader
		)
		batch.append("people", {"member": conductor, "role": "Live class conductor"})
		batch.save()
		live_class = frappe.get_doc(
			{
				"doctype": "LMS Live Class",
				"title": "Graded Class",
				"batch_name": batch.name,
				"host": self.instructor,
				"date": add_days(nowdate(), 1),
				"time": "10:00:00",
				"duration": 60,
				"timezone": "Asia/Kolkata",
				"conferencing_provider": "Zoom",
				"start_url": START_URL,
				"join_url": JOIN_URL,
			}
		)
		live_class.db_insert()
		self._create_batch_enrollment(grader, batch.name)
		frappe.set_user(grader)
		self.assertRaises(frappe.PermissionError, start_live_class, live_class.name)
		mine = [row for row in get_my_live_classes() if row.name == live_class.name]
		self.assertEqual((mine[0].start_url, mine[0].can_start), (None, False))
		frappe.set_user(conductor)
		start_live_class(live_class.name)
		self.assertEqual(frappe.local.response["location"], START_URL)

	def test_only_the_batchs_staff_start_the_class(self):
		frappe.set_user(self.evaluator)
		self.assertRaises(frappe.PermissionError, start_live_class, self.live_class)
		frappe.set_user(self.instructor)
		start_live_class(self.live_class)
		self.assertEqual(frappe.local.response["location"], START_URL)
		listed = [row for row in get_admin_live_classes() if row.name == self.live_class]
		self.assertTrue(listed[0].can_start)
