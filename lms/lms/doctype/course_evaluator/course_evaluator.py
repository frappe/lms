# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

from datetime import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, get_fullname, get_system_timezone, get_time, getdate, nowdate, nowtime

from lms.lms.access.course import check_can_book_evaluation
from lms.lms.evaluator_calendar import get_evaluator_calendar, is_google_calendar_enabled
from lms.lms.people import can_grade, forget_evaluator, get_graders
from lms.lms.roles import MODERATOR_ROLES, STAFF_ROLES, Member, Role
from lms.lms.utils import (
	convert_from_system_timezone,
	format_timezone,
	get_evaluation_display_timezone,
	get_evaluator,
)


class CourseEvaluator(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.evaluator_schedule.evaluator_schedule import EvaluatorSchedule

		evaluator: DF.Link
		full_name: DF.Data | None
		schedule: DF.Table[EvaluatorSchedule]
		unavailable_from: DF.Date | None
		unavailable_to: DF.Date | None
		user_image: DF.AttachImage | None
		username: DF.Data | None
	# end: auto-generated types

	def validate(self):
		self.validate_time_slots()
		self.validate_unavailability()

	def on_update(self):
		"""Being a Course Evaluator is holding the Batch Evaluator role."""
		Member(self.evaluator).grant(Role.EVALUATOR)

	def on_trash(self):
		Member(self.evaluator).revoke(Role.EVALUATOR)
		forget_evaluator(self.evaluator)

	def validate_unavailability(self):
		if (
			self.unavailable_from
			and self.unavailable_to
			and getdate(self.unavailable_to) < getdate(self.unavailable_from)
		):
			frappe.throw(_("Unavailable From Date cannot be greater than Unavailable To Date"))

	def validate_time_slots(self):
		for schedule in self.schedule:
			if get_time(schedule.start_time) >= get_time(schedule.end_time):
				frappe.throw(_("Start Time cannot be greater than End Time"))

			self.validate_overlaps(schedule)

	def validate_overlaps(self, schedule):
		same_day_slots = list(
			filter(lambda x: x.day == schedule.day and x.name != schedule.name, self.schedule)
		)
		overlap = False

		for slot in same_day_slots:
			if get_time(schedule.start_time) <= get_time(slot.start_time) < get_time(schedule.end_time):
				overlap = True
			if get_time(schedule.start_time) < get_time(slot.end_time) <= get_time(schedule.end_time):
				overlap = True
			if get_time(slot.start_time) < get_time(schedule.start_time) and get_time(
				schedule.end_time
			) < get_time(slot.end_time):
				overlap = True

			if overlap:
				frappe.throw(_("Slot Times are overlapping for some schedules."))


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def search_evaluators(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list[tuple[str, str]]:
	"""A Link picker's Course Evaluators as (username, full name), matched on the full name or
	username. The records are named by user ID, which is the email for users created before Frappe v17."""
	frappe.only_for(STAFF_ROLES)
	CourseEvaluator = frappe.qb.DocType("Course Evaluator")
	User = frappe.qb.DocType("User")
	pattern = f"%{txt}%"
	return (
		frappe.qb.from_(CourseEvaluator)
		.join(User)
		.on(User.name == CourseEvaluator.evaluator)
		.select(User.username, User.full_name)
		.where((User.enabled == 1) & User.username.isnotnull())
		.where(User.full_name.like(pattern) | User.username.like(pattern))
		.orderby(User.full_name)
		.limit(page_len)
		.offset(start)
	).run()


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_schedule(course: str, batch: str | None = None) -> list[dict]:
	"""The free slots of a course or batch the caller may book, by display day: times only,
	no evaluator, booking or time off. The booking picks which Grader takes the slot."""
	check_can_book_evaluation(course, batch, frappe.session.user)
	start_date = nowdate()
	end_date = get_schedule_range_end_date(start_date, batch)
	slots = {}
	for evaluator in get_schedulable_graders(course, batch):
		for slot in get_open_slots(evaluator, start_date, end_date):
			slots.setdefault((slot.date, str(slot.start_time), str(slot.end_time)), slot)
	available = sorted(slots.values(), key=lambda slot: (slot.date, get_time(slot.start_time)))
	return group_slots_by_display_date(available, get_evaluation_display_timezone(course, batch))


def offers_slot(evaluator: str, day: str, start_time: str, end_time: str) -> bool:
	"""Whether the evaluator's weekly schedule has this exact slot, as get_schedule offers it."""
	return any(
		slot.day == day
		and get_time(slot.start_time) == get_time(start_time)
		and get_time(slot.end_time) == get_time(end_time)
		for slot in get_evaluator_schedule(evaluator)
	)


def slots_overlap(slot: dict, other: dict) -> bool:
	return get_time(slot["start_time"]) < get_time(other["end_time"]) and get_time(
		other["start_time"]
	) < get_time(slot["end_time"])


def get_schedulable_graders(course: str, batch: str | None = None) -> list[str]:
	"""Graders who can still grade and have a Course Evaluator schedule, the default evaluator first."""
	graders = dict.fromkeys(
		grader for grader in [get_evaluator(course, batch), *get_graders(course, batch)] if grader
	)
	return [
		grader for grader in graders if can_grade(grader) and frappe.db.exists("Course Evaluator", grader)
	]


def get_open_slots(evaluator: str, start_date, end_date) -> list:
	all_slots = get_all_slots(evaluator, start_date, end_date)
	return remove_booked_slots(all_slots, get_booked_slots(evaluator, start_date, end_date))


def get_free_grader(course: str, batch: str | None, date, start_time, end_time) -> str | None:
	"""A Grader free at this slot, a batch's in turn, else the default evaluator so the
	slot checks name who is busy."""
	wanted = (get_time(start_time), get_time(end_time))
	free = [
		evaluator
		for evaluator in get_schedulable_graders(course, batch)
		if wanted
		in [
			(get_time(slot.start_time), get_time(slot.end_time))
			for slot in get_open_slots(evaluator, date, date)
		]
	]
	if not free:
		return get_evaluator(course, batch)
	return get_next_in_turn(free, batch) if batch else free[0]


def get_next_in_turn(graders: list[str], batch: str) -> str:
	"""The Grader booked longest ago in this batch; one never booked goes first."""
	booked = frappe.get_all(
		"LMS Certificate Request",
		{"batch_name": batch, "evaluator": ["in", graders]},
		pluck="evaluator",
		order_by="creation desc",
	)
	return max(graders, key=lambda grader: booked.index(grader) if grader in booked else len(booked))


def get_all_slots(evaluator, start_date, end_date):
	schedule = get_evaluator_schedule(evaluator)
	unavailable_dates = get_unavailable_dates(evaluator)
	all_slots = []
	current_date = getdate(start_date)
	end_date = getdate(end_date)

	while current_date <= end_date:
		if current_date in unavailable_dates:
			current_date = add_days(current_date, 1)
			continue
		day_of_week = current_date.strftime("%A")
		slots_for_day = [x for x in schedule if x.day == day_of_week]
		for slot in slots_for_day:
			if slot_has_started(current_date, slot.start_time):
				continue
			all_slots.append(
				frappe._dict(
					{
						"day": day_of_week,
						"date": current_date,
						"start_time": slot.start_time,
						"end_time": slot.end_time,
					}
				)
			)
		current_date = add_days(current_date, 1)
	return all_slots


def slot_has_started(date, start_time) -> bool:
	"""Both clocks are system time, and the strict `<` is the one
	LMSCertificateRequest.validate_slot_times books against, so a slot
	starting exactly now still counts. A picker that offers what the validator
	rejects is what put "You cannot schedule evaluations for past slots." in
	front of a learner who picked the first slot shown. Named apart from
	lms.lms.utils.has_started_today, which asks the same question of a batch.
	"""
	return getdate(date) == getdate() and get_time(start_time) < get_time(nowtime())


def get_evaluator_schedule(evaluator):
	return frappe.get_all(
		"Evaluator Schedule",
		filters={
			"parent": evaluator,
		},
		fields=["day", "start_time", "end_time"],
		order_by="start_time",
	)


def get_booked_slots(evaluator, start_date, end_date):
	date = ["between", [start_date, end_date]]
	return frappe.get_all(
		"LMS Certificate Request",
		filters={
			"evaluator": evaluator,
			"date": date,
			"status": ["!=", "Cancelled"],
		},
		fields=["start_time", "end_time", "date"],
	)


def remove_booked_slots(all_slots, booked_slots):
	"""Drop every slot a live booking overlaps, the rule LMSCertificateRequest.slot_filters holds."""
	return [
		slot
		for slot in all_slots
		if not any(slot.date == booked.date and slots_overlap(slot, booked) for booked in booked_slots)
	]


def group_slots_by_display_date(all_slots, timezone):
	"""Group by the date each slot falls on *in the display timezone*.

	Grouping has to happen after conversion, not before: an evaluator's Monday
	09:00 in Asia/Kolkata is Sunday 20:30 in America/Los_Angeles, so a Monday
	schedule row legitimately produces Sunday slots for a US-West batch.

	Each slot carries both clocks. `date`/`start_time`/`end_time` are the system
	values the booking is submitted with. Everything downstream (`validate_slot`,
	past-slot rejection, completion, the calendar event) reads system time.
	`display_*` is what the learner sees. One display group can hold slots from
	two different system dates, so the system date lives on the slot, not the group.
	"""
	groups = {}
	for slot in all_slots:
		display_date, display_start = convert_from_system_timezone(slot.date, slot.start_time, timezone)
		display_end_date, display_end = convert_from_system_timezone(slot.date, slot.end_time, timezone)
		date_str = display_date.strftime("%Y-%m-%d")

		if date_str not in groups:
			groups[date_str] = {
				"display_date": date_str,
				"display_day": display_date.strftime("%A"),
				"display_timezone": timezone,
				"display_timezone_label": format_timezone(
					timezone, datetime.combine(display_date, display_start)
				),
				"slots": [],
			}

		groups[date_str]["slots"].append(
			{
				"date": slot.date.strftime("%Y-%m-%d"),
				"day": slot.day,
				"start_time": slot.start_time,
				"end_time": slot.end_time,
				"display_start_time": display_start.strftime("%H:%M:%S"),
				"display_end_time": display_end.strftime("%H:%M:%S"),
				# A slot that sits inside one system day can straddle midnight once
				# converted: 17:00-19:00 Asia/Kolkata is 23:30-01:30 in
				# Pacific/Auckland. Without this the picker would render
				# "23:30 - 01:30" under one date and say nothing about which day the
				# slot ends on.
				"display_end_date": display_end_date.strftime("%Y-%m-%d"),
			}
		)

	for group in groups.values():
		group["slots"].sort(key=lambda slot: slot["display_start_time"])

	return [groups[date_str] for date_str in sorted(groups)]


def get_evaluator_availability(evaluator):
	return frappe.db.get_value(
		"Course Evaluator", evaluator, ["unavailable_from", "unavailable_to"], as_dict=1
	)


def get_unavailable_dates(evaluator):
	availability = get_evaluator_availability(evaluator)
	unavailable_dates = []
	if availability and availability.unavailable_from and availability.unavailable_to:
		current_date = getdate(availability.unavailable_from)
		end_date = getdate(availability.unavailable_to)

		while current_date <= end_date:
			unavailable_dates.append(current_date)
			current_date = add_days(current_date, 1)
	return unavailable_dates


def clear_expired_time_off():
	"""Daily: time off that ended before today no longer blocks anything."""
	evaluator = frappe.qb.DocType("Course Evaluator")
	(
		frappe.qb.update(evaluator)
		.set(evaluator.unavailable_from, None)
		.set(evaluator.unavailable_to, None)
		.where(evaluator.unavailable_to < getdate())
	).run()


def get_schedule_range_end_date(start_date, batch=None):
	end_date = add_days(start_date, 60)
	if batch:
		batch_end_date = frappe.db.get_value("LMS Batch", batch, "evaluation_end_date")
		if batch_end_date and batch_end_date < getdate(end_date):
			end_date = getdate(batch_end_date)

	return end_date


@frappe.whitelist(methods=["GET"])
def get_evaluator_details(evaluator: str) -> dict:
	"""An evaluator's slots, unavailability and calendar state, for themselves or a Moderator."""
	# Same rule as the writes: your own, or anyone's if you are a Moderator. A
	# role check alone let any Batch Evaluator read every other evaluator's
	# schedule, unavailability and calendar. The profile page's redirect is
	# client-side, so it stops nobody calling the endpoint directly.
	evaluator = enforce_evaluator_access(evaluator)

	# Reading must not write. Saving a Course Evaluator runs
	# CourseEvaluator.on_update, which *grants* the target the
	# Batch Evaluator role. This endpoint is reached with whatever user the
	# profile page is showing. The record is created on the first write instead
	# (see get_owned_evaluator_doc), where it is a deliberate act.
	if frappe.db.exists("Course Evaluator", {"evaluator": evaluator}):
		doc = frappe.get_doc("Course Evaluator", evaluator)
	else:
		doc = frappe.new_doc("Course Evaluator")
		doc.evaluator = evaluator

	return {
		"slots": doc.as_dict(),
		"calendar": get_evaluator_calendar(evaluator),
		"google_enabled": is_google_calendar_enabled(),
		# Says whether the empty state links to Google Settings or asks for an admin.
		"can_configure_google": bool(frappe.has_permission("Google Settings", "write")),
		# Evaluator Schedule holds bare wall-clock times and the whole booking
		# pipeline reads them as system time, so the editor has to say so.
		"timezone": format_timezone(get_system_timezone()),
		# schedule_evals only puts bookings on the evaluator's calendar when this is on.
		"evaluation_invites": bool(
			frappe.db.get_single_value("LMS Settings", "send_calendar_invite_for_evaluations")
		),
		"can_configure_invites": bool(frappe.has_permission("LMS Settings", "write")),
	}


EVALUATOR_ROLES = ["Batch Evaluator", *MODERATOR_ROLES]


EVALUATOR_SLOT_DAYS = {
	"Monday",
	"Tuesday",
	"Wednesday",
	"Thursday",
	"Friday",
	"Saturday",
	"Sunday",
}


def validate_evaluator_name(evaluator: str) -> str:
	if not isinstance(evaluator, str) or not evaluator.strip():
		frappe.throw(_("Evaluator is required."))
	return evaluator.strip()


def enforce_evaluator_access(evaluator: str) -> str:
	"""View your own availability, or anyone's as a Moderator; writes are owner-only
	(get_owned_evaluator_doc). The role gate matters too: without it anyone could name
	themselves and reach the write path, which provisions a Course Evaluator and its role."""
	frappe.only_for(EVALUATOR_ROLES)
	return check_evaluator_access(validate_evaluator_name(evaluator))


def check_evaluator_access(evaluator: str) -> str:
	if evaluator != frappe.session.user and not Member().is_moderator:
		frappe.throw(_("You can only see or change your own availability."), frappe.PermissionError)

	if not frappe.db.exists("User", evaluator):
		frappe.throw(_("Evaluator {0} not found").format(evaluator), frappe.DoesNotExistError)

	# Only a Batch Evaluator can be picked as a course or batch evaluator (that
	# role and the Course Evaluator record move together), so nobody else has
	# availability to keep. A Moderator gives the role from the Roles tab.
	if "Batch Evaluator" not in frappe.get_roles(evaluator):
		frappe.throw(
			_("{0} doesn't have the Batch Evaluator role, so they have no availability to set.").format(
				get_fullname(evaluator)
			),
			frappe.PermissionError,
			title=_("Not an evaluator"),
		)

	return evaluator


def get_owned_evaluator_doc(evaluator: str, create: bool = False):
	"""Resolve the caller's own availability for a write; naming anyone else,
	a Moderator included, is refused. `create` only on add/save, after their
	arguments are validated: saving a Course Evaluator grants Batch Evaluator."""
	evaluator = validate_evaluator_name(evaluator)
	if evaluator != frappe.session.user:
		frappe.throw(_("You can only change your own availability."), frappe.PermissionError)
	frappe.only_for(EVALUATOR_ROLES)
	evaluator = check_evaluator_access(evaluator)

	if frappe.db.exists("Course Evaluator", evaluator):
		return frappe.get_doc("Course Evaluator", evaluator)

	if not create:
		frappe.throw(
			_("{0} has no availability set up yet.").format(get_fullname(evaluator)), frappe.DoesNotExistError
		)

	doc = frappe.new_doc("Course Evaluator")
	doc.evaluator = evaluator
	# `autoname: field:evaluator` makes the evaluator the primary key, so a
	# concurrent first write is a duplicate rather than a second row.
	frappe.db.savepoint("create_evaluator")
	try:
		# nosemgrep: lms-unjustified-ignore-permissions - the caller's own record, checked above; Batch Evaluators hold no Course Evaluator create
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point="create_evaluator")
		return frappe.get_doc("Course Evaluator", evaluator)

	return doc


def validate_slot_time(value: str) -> str:
	"""`get_time` raises a bare ValueError from dateutil on junk, which reaches
	the client as a 500 instead of a message."""
	if not isinstance(value, str) or not value.strip():
		frappe.throw(_("A time is required."))

	try:
		get_time(value.strip())
	except Exception:
		frappe.throw(_("{0} is not a valid time.").format(value))

	return value.strip()


def validate_unavailability_date(value: str | None) -> str | None:
	"""Clearing a date is legitimate; an unparseable one must not reach the
	Date column, where it fails at SQL time."""
	if value is None or (isinstance(value, str) and not value.strip()):
		return None

	if not isinstance(value, str):
		frappe.throw(_("A date is required."))

	try:
		getdate(value.strip())
	except Exception:
		frappe.throw(_("{0} is not a valid date.").format(value))

	return value.strip()


EVALUATOR_MAX_SLOTS = 100


def validate_schedule_row(row, position: int) -> dict:
	if not isinstance(row, dict):
		frappe.throw(_("Row {0} of the schedule is not a time range.").format(position))

	day = row.get("day")
	if day not in EVALUATOR_SLOT_DAYS:
		frappe.throw(_("Row {0}: {1} is not a valid day.").format(position, day))

	return {
		"day": day,
		"start_time": validate_slot_time(row.get("start_time")),
		"end_time": validate_slot_time(row.get("end_time")),
	}


@frappe.whitelist(methods=["POST"])
def save_evaluator_availability(
	schedule: list, unavailable_from: str | None = None, unavailable_to: str | None = None
):
	"""Replace the caller's weekly schedule and time off in one save. Always the
	caller's own: a Moderator reviews other evaluators' availability, never edits
	it here."""
	if not isinstance(schedule, list):
		frappe.throw(_("Schedule must be a list of time ranges."))
	if len(schedule) > EVALUATOR_MAX_SLOTS:
		frappe.throw(_("Keep the schedule under {0} time ranges.").format(EVALUATOR_MAX_SLOTS))

	rows = [validate_schedule_row(row, position) for position, row in enumerate(schedule, start=1)]
	unavailable_from = validate_unavailability_date(unavailable_from)
	unavailable_to = validate_unavailability_date(unavailable_to)
	if bool(unavailable_from) != bool(unavailable_to):
		frappe.throw(_("Set both dates of the time off, or clear it."), title=_("Time off incomplete"))

	doc = get_owned_evaluator_doc(frappe.session.user, create=True)
	doc.schedule = []
	for row in rows:
		doc.append("schedule", row)
	doc.unavailable_from = unavailable_from
	doc.unavailable_to = unavailable_to
	# nosemgrep: lms-unjustified-ignore-permissions - caller's own record only (get_owned_evaluator_doc on session user); evaluators have no Course Evaluator write permission
	doc.save(ignore_permissions=True)
	return get_evaluator_details(frappe.session.user)
