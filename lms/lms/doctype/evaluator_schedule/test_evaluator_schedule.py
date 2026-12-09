# Copyright (c) 2022, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import add_days, format_time, getdate, to_timedelta

from lms.lms.doctype.evaluator_schedule import evaluator_schedule
from lms.lms.doctype.evaluator_schedule.evaluator_schedule import (
	get_schedule,
	get_schedule_range_end_date,
	group_slots_by_display_date,
)
from lms.lms.doctype.lms_certificate_request.lms_certificate_request import request_evaluation
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import set_member_roles
from lms.patches.v2_0 import create_evaluator_schedules

EVALUATOR_NOWTIME = "lms.lms.doctype.evaluator_schedule.evaluator_schedule.nowtime"
REQUEST_NOWTIME = "lms.lms.doctype.lms_certificate_request.lms_certificate_request.nowtime"
EVALUATOR_GETDATE = "lms.lms.doctype.evaluator_schedule.evaluator_schedule.getdate"
REQUEST_GETDATE = "lms.lms.doctype.lms_certificate_request.lms_certificate_request.getdate"
# get_schedule anchors its window on nowdate() and then walks it with
# getdate(). Pinning one clock and not the other leaves a test that starts
# just before midnight asserting against two different days.
EVALUATOR_NOWDATE = "lms.lms.doctype.evaluator_schedule.evaluator_schedule.nowdate"


def _frozen_getdate(frozen_date):
	"""getdate() with no args means "today"; a midnight rollover mid-test must
	not change it. Forward calls that ask about a specific date untouched."""

	def _getdate(value=None):
		return frozen_date if value is None else getdate(value)

	return _getdate


class TestEvaluatorSchedule(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.admin = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor", "LMS Evaluator"]
		)
		cls.course = cls._create_course()
		cls.evaluator = cls._create_evaluator()
		cls.batch = cls._create_batch(cls.course.name)
		cls.learner = cls._create_user_with_other_email("Schedule Learner", ["LMS Student"]).name
		cls._create_enrollment(cls.learner, cls.course.name)
		cls._create_batch_enrollment(cls.learner, cls.batch.name)

	def setUp(self):
		super().setUp()
		frappe.set_user(self.learner)

	def _slots(self, schedule):
		"""Every slot, flattened. Groups are keyed by *display* date, so nothing
		timezone-independent can be asserted about them; the system values each
		slot carries are what the booking is made of."""
		return [slot for row in schedule for slot in row.get("slots")]

	def test_a_batchs_graders_take_turns(self):
		graders = [self.evaluator.name, self.other_grader]
		turns = []
		for hour in (10, 11, 12):
			turns.append(get_next_in_turn(graders, self.batch.name))
			request = frappe.new_doc("LMS Certificate Request")
			request.update(
				{
					"course": self.course.name,
					"batch_name": self.batch.name,
					"member": self.admin.name,
					"evaluator": turns[-1],
					"date": add_days(getdate(), 1),
					"start_time": f"{hour}:00:00",
					"end_time": f"{hour}:30:00",
				}
			)
			# Whose turn it is, not whether the slot is open, is what is measured.
			request.flags.ignore_validate = True
			request.insert()
		self.assertEqual(turns, [graders[0], graders[1], graders[0]])

	@patch(EVALUATOR_NOWTIME, return_value="00:00:00")
	def test_schedule_day_and_time(self, _evaluator_nowtime):
		# Every clock is pinned for the same reason test_schedule_dates pins
		# them: unfrozen, today's own slot drops out of the schedule the moment
		# its start time passes, taking the count below 14 for the rest of the
		# day. That a started slot is withheld has its own tests.
		today = getdate()
		with (
			patch(EVALUATOR_GETDATE, side_effect=_frozen_getdate(today)),
			patch(EVALUATOR_NOWDATE, return_value=str(today)),
		):
			schedule = get_schedule(self.batch.courses[0].course, self.batch.name)
		days = ["Monday", "Wednesday"]
		self.assertGreaterEqual(len(schedule), 14)
		for slot in self._slots(schedule):
			self.assertIn(slot.get("day"), days)
			if slot.get("day") == "Monday":
				self.assertEqual(format_time(slot.get("start_time"), "HH:mm:ss"), "10:00:00")
				self.assertEqual(format_time(slot.get("end_time"), "HH:mm:ss"), "12:00:00")
			if slot.get("day") == "Wednesday":
				self.assertEqual(format_time(slot.get("start_time"), "HH:mm:ss"), "14:00:00")
				self.assertEqual(format_time(slot.get("end_time"), "HH:mm:ss"), "16:00:00")

	@patch(EVALUATOR_NOWTIME, return_value="00:00:00")
	def test_schedule_dates(self, _evaluator_nowtime):
		today = getdate()
		with (
			patch(EVALUATOR_GETDATE, side_effect=_frozen_getdate(today)),
			patch(EVALUATOR_NOWDATE, return_value=str(today)),
		):
			schedule = get_schedule(self.batch.courses[0].course, self.batch.name)
			dates = sorted({getdate(slot.get("date")) for slot in self._slots(schedule)})
		self.assertEqual(dates[0], self.calculated_first_date_of_schedule(today))
		self.assertEqual(dates[-1], self.calculated_last_date_of_schedule(today))

	def test_every_slot_carries_both_clocks(self):
		# The booking submits the system values; the picker renders the display
		# ones. A slot missing either is unbookable or unlabelled.
		for slot in self._slots(get_schedule(self.batch.courses[0].course, self.batch.name)):
			for field in ("date", "day", "start_time", "end_time"):
				self.assertIsNotNone(slot.get(field))
			for field in ("display_start_time", "display_end_time"):
				self.assertRegex(slot.get(field), r"^\d{2}:\d{2}:\d{2}$")

	def test_groups_are_labelled_with_the_display_timezone(self):
		frappe.db.set_value("LMS Batch", self.batch.name, "timezone", "Europe/Berlin")
		schedule = get_schedule(self.batch.courses[0].course, self.batch.name)
		for row in schedule:
			self.assertEqual(row.get("display_timezone"), "Europe/Berlin")
			self.assertTrue(row.get("display_timezone_label").startswith("Europe/Berlin (GMT"))

	@patch("lms.lms.utils.get_system_timezone", return_value="Asia/Kolkata")
	def test_course_slots_are_shown_in_the_course_timezone(self, _system_timezone):
		frappe.db.set_value(
			"LMS Course",
			self.course.name,
			{"evaluation": 1, "timezone": "Asia/Tokyo"},
		)
		self._set_evaluator(self.course.name, self.evaluator.name)
		schedule = get_schedule(self.course.name)
		self.assertTrue(schedule)
		for row in schedule:
			self.assertEqual(row.get("display_timezone"), "Asia/Tokyo")
		monday = next(
			slot
			for slot in self._slots(schedule)
			if format_time(slot.get("start_time"), "HH:mm:ss") == "10:00:00"
		)
		# 10:00 in Asia/Kolkata is 13:30 in Asia/Tokyo, which keeps no DST.
		self.assertEqual(monday.get("display_start_time"), "13:30:00")

	def calculated_first_date_of_schedule(self, today):
		# Only correct while no slot today has started, which is why the caller
		# pins the clock: once one has, the first date also depends on the
		# fixture's unavailable window and this arithmetic no longer models it.
		offset_monday = (0 - today.weekday() + 7) % 7  # 0 for Monday
		offset_wednesday = (2 - today.weekday() + 7) % 7  # 2 for Wednesday
		if offset_monday < offset_wednesday:
			first_date = add_days(today, offset_monday)
		else:
			first_date = add_days(today, offset_wednesday)
		return first_date

	def calculated_last_date_of_schedule(self, today):
		last_day = getdate(get_schedule_range_end_date(today, self.batch.name))
		while last_day.weekday() not in (0, 2):
			last_day = add_days(last_day, -1)

		return last_day

	def test_unavailability_dates(self):
		unavailable_from = getdate(self.evaluator.unavailable_from)
		unavailable_to = getdate(self.evaluator.unavailable_to)
		schedule = get_schedule(self.batch.courses[0].course, self.batch.name)
		for slot in self._slots(schedule):
			schedule_date = getdate(slot.get("date"))
			self.assertFalse(unavailable_from < schedule_date < unavailable_to)


class TestTodaysSlots(BaseTestUtils):
	"""get_schedule and LMSCertificateRequest.validate have to agree on which of
	today's slots are still bookable, or the picker offers one and the booking
	throws."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Frozen once, up front: get_schedule and LMSCertificateRequest.validate
		# both read "today" off the clock, and a midnight rollover mid-run must
		# not let them disagree. _todays_slots asserts against cls.today, so the
		# window get_schedule builds has to start on that date too.
		cls.today = getdate()
		frozen_getdate = _frozen_getdate(cls.today)
		patchers = [
			patch(EVALUATOR_GETDATE, side_effect=frozen_getdate),
			patch(REQUEST_GETDATE, side_effect=frozen_getdate),
			patch(EVALUATOR_NOWDATE, return_value=str(cls.today)),
		]
		for patcher in patchers:
			patcher.start()
			cls.addClassCleanup(patcher.stop)
		cls.instructor = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor"]
		)
		cls.course = cls._create_course()
		cls.evaluator = cls._create_evaluator_working_today()
		frappe.db.set_value(
			"LMS Course",
			cls.course.name,
			{"enable_certification": 1, "evaluation": 1},
		)
		cls._set_evaluator(cls.course.name, cls.evaluator.name)
		cls.learner = cls._create_user_with_other_email("Today Learner", ["LMS Student"]).name
		cls._create_enrollment(cls.learner, cls.course.name)

	def setUp(self):
		super().setUp()
		frappe.set_user(self.learner)

	@classmethod
	def _create_evaluator_working_today(cls):
		# Built once per class: the schedule is keyed to today's weekday, so a
		# fixture left behind by an earlier day carries the wrong one.
		email = f"today.evaluator.{frappe.generate_hash(length=8)}@example.com"
		cls._create_user(email, "Today", "Evaluator", ["LMS Evaluator"])
		# The role grant made the schedule.
		evaluator = frappe.get_doc("Evaluator Schedule", email)
		today = cls.today.strftime("%A")
		evaluator.append("schedule", {"day": today, "start_time": "09:00:00", "end_time": "10:00:00"})
		evaluator.append("schedule", {"day": today, "start_time": "16:00:00", "end_time": "17:00:00"})
		evaluator.save()
		return evaluator

	def _todays_slots(self, schedule):
		today = self.today.strftime("%Y-%m-%d")
		return [slot for row in schedule for slot in row["slots"] if slot["date"] == today]

	def _start_times(self, slots):
		return [format_time(slot["start_time"], "HH:mm:ss") for slot in slots]

	def test_todays_slots_by_current_clock_time(self):
		cases = [
			("already_started_slot_not_offered", "12:00:00", ["16:00:00"]),
			("slot_starting_exactly_now_still_offered", "16:00:00", ["16:00:00"]),
			("no_slots_once_all_have_started", "18:00:00", []),
		]
		for case, now, expected_start_times in cases:
			with self.subTest(case=case):
				with patch(EVALUATOR_NOWTIME, return_value=now):
					slots = self._todays_slots(get_schedule(self.course.name))
					self.assertEqual(self._start_times(slots), expected_start_times)

	@patch(REQUEST_NOWTIME, return_value="12:00:00")
	@patch(EVALUATOR_NOWTIME, return_value="12:00:00")
	def test_every_slot_offered_for_today_can_be_booked(self, _evaluator_nowtime, _request_nowtime):
		slots = self._todays_slots(get_schedule(self.course.name))
		self.assertTrue(slots)
		for slot in slots:
			fields = [str(slot[key]) for key in ("date", "start_time", "end_time")]
			request_evaluation(self.course.name, *fields)


@patch("lms.lms.utils.get_system_timezone", return_value="Asia/Kolkata")
class TestSlotGrouping(UnitTestCase):
	"""Grouping runs after conversion, so a schedule row's day is not the day the
	learner sees it on."""

	def _slot(self, date, start, end, day):
		return frappe._dict(
			{
				"day": day,
				"date": getdate(date),
				"start_time": to_timedelta(start),
				"end_time": to_timedelta(end),
			}
		)

	def test_slots_stay_put_within_the_same_zone(self, _system_timezone):
		groups = group_slots_by_display_date(
			[self._slot("2026-08-03", "10:00:00", "12:00:00", "Monday")], "Asia/Kolkata"
		)
		self.assertEqual(len(groups), 1)
		self.assertEqual(groups[0]["display_date"], "2026-08-03")
		self.assertEqual(groups[0]["display_day"], "Monday")
		self.assertEqual(groups[0]["slots"][0]["display_start_time"], "10:00:00")

	def test_monday_slots_land_on_sunday_for_us_west(self, _system_timezone):
		groups = group_slots_by_display_date(
			[self._slot("2026-08-03", "09:00:00", "10:00:00", "Monday")], "America/Los_Angeles"
		)
		self.assertEqual(groups[0]["display_date"], "2026-08-02")
		self.assertEqual(groups[0]["display_day"], "Sunday")
		self.assertEqual(groups[0]["display_timezone_label"], "America/Los_Angeles (GMT-7:00)")

		slot = groups[0]["slots"][0]
		self.assertEqual(slot["display_start_time"], "20:30:00")
		# Untouched: this is what the booking submits.
		self.assertEqual(slot["date"], "2026-08-03")
		self.assertEqual(slot["day"], "Monday")

	def test_one_display_day_can_hold_two_system_dates(self, _system_timezone):
		groups = group_slots_by_display_date(
			[
				self._slot("2026-08-03", "09:00:00", "10:00:00", "Monday"),
				self._slot("2026-08-02", "23:00:00", "23:30:00", "Sunday"),
			],
			"America/Los_Angeles",
		)
		self.assertEqual(len(groups), 1)
		self.assertEqual(groups[0]["display_date"], "2026-08-02")
		self.assertEqual([slot["date"] for slot in groups[0]["slots"]], ["2026-08-02", "2026-08-03"])
		# Sorted by what is rendered, not by what is stored.
		self.assertEqual(
			[slot["display_start_time"] for slot in groups[0]["slots"]],
			["10:30:00", "20:30:00"],
		)

	def test_label_follows_dst_across_the_range(self, _system_timezone):
		# America/Santiago flips GMT-4 -> GMT-3 in September.
		groups = group_slots_by_display_date(
			[
				self._slot("2026-08-03", "12:00:00", "13:00:00", "Monday"),
				self._slot("2026-10-05", "12:00:00", "13:00:00", "Monday"),
			],
			"America/Santiago",
		)
		labels = [row["display_timezone_label"] for row in groups]
		self.assertEqual(labels, ["America/Santiago (GMT-4:00)", "America/Santiago (GMT-3:00)"])

	def test_end_carries_its_own_display_date_when_it_crosses_midnight(self, _system_timezone):
		# 17:00-19:00 Asia/Kolkata is 23:30-01:30 in Pacific/Auckland: the slot sits
		# inside one system day but straddles midnight once converted, so the end
		# needs its own date or the picker cannot say which day it finishes on.
		groups = group_slots_by_display_date(
			[self._slot("2026-08-03", "17:00:00", "19:00:00", "Monday")], "Pacific/Auckland"
		)
		self.assertEqual(groups[0]["display_date"], "2026-08-03")

		slot = groups[0]["slots"][0]
		self.assertEqual(slot["display_start_time"], "23:30:00")
		self.assertEqual(slot["display_end_time"], "01:30:00")
		self.assertEqual(slot["display_end_date"], "2026-08-04")

	def test_end_date_matches_the_group_when_it_does_not_cross_midnight(self, _system_timezone):
		groups = group_slots_by_display_date(
			[self._slot("2026-08-03", "09:00:00", "10:00:00", "Monday")], "America/Los_Angeles"
		)
		slot = groups[0]["slots"][0]
		self.assertEqual(slot["display_end_date"], groups[0]["display_date"])

	def test_legacy_free_text_zone_labels_without_converting(self, _system_timezone):
		groups = group_slots_by_display_date(
			[self._slot("2026-08-03", "10:00:00", "12:00:00", "Monday")], "IST (GMT+5:30)"
		)
		self.assertEqual(groups[0]["display_date"], "2026-08-03")
		self.assertEqual(groups[0]["display_timezone_label"], "IST (GMT+5:30)")
		self.assertEqual(groups[0]["slots"][0]["display_start_time"], "10:00:00")


class TestEvaluatorRoleCRUD(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.admin = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor", "LMS Evaluator"]
		)
		cls.test_user = cls._create_user("eval_test@example.com", "Eval", "Tester", ["LMS Student"])

	def _has_batch_evaluator_role(self, user):
		return frappe.db.exists("Has Role", {"parent": user, "role": "LMS Evaluator"})

	def _has_schedule(self, user):
		return frappe.db.exists("Evaluator Schedule", {"evaluator": user})

	def test_granting_the_role_creates_the_schedule_and_revoking_keeps_it(self):
		"""A certificate may name the evaluator, so only the role says who grades."""
		frappe.delete_doc("Evaluator Schedule", self.test_user.email, ignore_missing=True)
		frappe.set_user("frappe@example.com")
		set_member_roles(self.test_user.email, ["LMS Student", "LMS Evaluator"])
		self.assertTrue(self._has_schedule(self.test_user.email))
		set_member_roles(self.test_user.email, ["LMS Student"])
		frappe.set_user("Administrator")

		self.assertFalse(self._has_batch_evaluator_role(self.test_user.email))
		self.assertTrue(self._has_schedule(self.test_user.email))

	def test_saving_an_evaluator_with_a_schedule_does_not_load_it(self):
		holder = self._create_user_with_other_email("Saved", ["LMS Evaluator"])
		self.assertTrue(self._has_schedule(holder.name))
		with patch.object(evaluator_schedule, "ensure_evaluator_schedule") as ensure:
			holder.save()
		ensure.assert_not_called()

	def test_the_backfill_gives_every_holder_a_schedule(self):
		holder = self._create_user_with_other_email("Backfill", ["LMS Evaluator"]).name
		frappe.delete_doc("Evaluator Schedule", holder)
		create_evaluator_schedules.execute()
		create_evaluator_schedules.execute()
		self.assertTrue(self._has_schedule(holder))

	def test_deleting_the_user_deletes_their_schedule(self):
		holder = self._create_user_with_other_email("Leaving", ["LMS Evaluator"]).name
		self.assertTrue(self._has_schedule(holder))
		frappe.delete_doc("User", holder)
		self.assertFalse(self._has_schedule(holder))

	def test_saving_a_schedule_grants_no_role(self):
		frappe.set_user("frappe@example.com")
		set_member_roles(self.test_user.email, ["LMS Student"])
		frappe.set_user("Administrator")
		frappe.delete_doc("Evaluator Schedule", self.test_user.email, ignore_missing=True)
		frappe.get_doc({"doctype": "Evaluator Schedule", "evaluator": self.test_user.email}).insert()
		self.assertFalse(self._has_batch_evaluator_role(self.test_user.email))

	def test_remove_evaluator_role_no_error_when_missing(self):
		"""Removing role that doesn't exist should not raise an error."""
		frappe.set_user("frappe@example.com")
		set_member_roles(self.test_user.email, ["LMS Student"])
		frappe.set_user("Administrator")

		self.assertFalse(self._has_batch_evaluator_role(self.test_user.email))

	def test_reject_non_lms_role(self):
		"""Assigning a role outside LMS_ROLES should raise PermissionError."""
		frappe.set_user("frappe@example.com")
		self.assertRaises(frappe.PermissionError, set_member_roles, self.test_user.email, ["System Manager"])
		frappe.set_user("Administrator")

	def test_non_moderator_cannot_save_role(self):
		"""[A non-moderator user should not be able to assign roles.]"""
		frappe.set_user(self.test_user.email)
		self.assertRaises(frappe.PermissionError, set_member_roles, self.test_user.email, ["LMS Instructor"])
		frappe.set_user("Administrator")
