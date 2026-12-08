# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

from datetime import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, get_time, getdate, nowdate, nowtime

from lms.lms.access.course import check_can_book_evaluation
from lms.lms.people import forget_evaluator, get_graders
from lms.lms.roles import STAFF_ROLES, Member, Role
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
	"""Graders with a Course Evaluator schedule, the default evaluator first."""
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
