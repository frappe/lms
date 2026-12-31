"""Which evaluation times are free."""

from datetime import date, datetime, timedelta
from typing import Any

import frappe
from frappe.utils import add_days, get_time, getdate, nowtime

from lms.lms.people import get_active_graders
from lms.lms.schedule_utils import convert_from_system_timezone, format_timezone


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
	"""People Graders who can still grade and have a schedule, in People order."""
	return [
		grader
		for grader in get_active_graders(course, batch)
		if frappe.db.exists("Evaluator Schedule", grader)
	]


def get_open_slots(evaluator: str, start_date: date | str, end_date: date | str) -> list:
	all_slots = get_all_slots(evaluator, start_date, end_date)
	return remove_booked_slots(all_slots, get_booked_slots(evaluator, start_date, end_date))


def get_free_grader(
	course: str, batch: str | None, date: date | str, start_time: timedelta | str, end_time: timedelta | str
) -> str | None:
	"""A Grader free at this slot, a batch's in turn, else the first Grader, so the slot
	checks name who is busy."""
	graders = get_schedulable_graders(course, batch)
	wanted = (get_time(start_time), get_time(end_time))
	free = [
		grader
		for grader in graders
		if wanted
		in [
			(get_time(slot.start_time), get_time(slot.end_time))
			for slot in get_open_slots(grader, date, date)
		]
	]
	if not free:
		return next(iter(graders), None)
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


def get_all_slots(evaluator: str, start_date: date | str, end_date: date | str) -> list[frappe._dict]:
	schedule = get_evaluator_schedule(evaluator)
	all_slots = []
	current_date = getdate(start_date)
	end_date = getdate(end_date)
	unavailable_dates = get_unavailable_dates(evaluator, current_date, end_date)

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


def slot_has_started(date: date | str, start_time: timedelta | str) -> bool:
	"""Both clocks are system time, and the strict `<` is the one
	LMSCertificateRequest.validate_slot_times books against, so a slot
	starting exactly now still counts. A picker that offers what the validator
	rejects is what put "You cannot schedule evaluations for past slots." in
	front of a learner who picked the first slot shown. Named apart from
	lms.lms.batches.details.has_started_today, which asks the same question of a batch.
	"""
	return getdate(date) == getdate() and get_time(start_time) < get_time(nowtime())


def get_evaluator_schedule(evaluator: str) -> list[frappe._dict]:
	return frappe.get_all(
		"Evaluator Slot",
		filters={
			"parent": evaluator,
		},
		fields=["day", "start_time", "end_time"],
		order_by="start_time",
	)


def get_booked_slots(evaluator: str, start_date: date | str, end_date: date | str) -> list[frappe._dict]:
	return frappe.get_all(
		"LMS Certificate Request",
		filters={
			"evaluator": evaluator,
			"date": ["between", [start_date, end_date]],
			"status": ["!=", "Cancelled"],
		},
		fields=["start_time", "end_time", "date"],
	)


def remove_booked_slots(
	all_slots: list[frappe._dict], booked_slots: list[frappe._dict]
) -> list[frappe._dict]:
	"""Drop every slot a live booking overlaps, the rule LMSCertificateRequest.slot_filters holds."""
	return [
		slot
		for slot in all_slots
		if not any(slot.date == booked.date and slots_overlap(slot, booked) for booked in booked_slots)
	]


def group_slots_by_display_date(all_slots: list[frappe._dict], timezone: str) -> list[dict[str, Any]]:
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


def get_evaluator_availability(evaluator: str) -> frappe._dict:
	return frappe.db.get_value(
		"Evaluator Schedule", evaluator, ["unavailable_from", "unavailable_to"], as_dict=1
	)


def get_unavailable_dates(evaluator: str, start_date: date, end_date: date) -> list[date]:
	"""The evaluator's days off from `start_date` to `end_date`."""
	availability = get_evaluator_availability(evaluator)
	unavailable_dates = []
	if availability and availability.unavailable_from and availability.unavailable_to:
		current_date = max(getdate(availability.unavailable_from), start_date)
		end_date = min(getdate(availability.unavailable_to), end_date)

		while current_date <= end_date:
			unavailable_dates.append(current_date)
			current_date = add_days(current_date, 1)
	return unavailable_dates


def get_schedule_range_end_date(start_date: str, batch: str | None = None) -> str:
	end_date = add_days(start_date, 60)
	if batch:
		batch_end_date = frappe.db.get_value("LMS Batch", batch, "evaluation_end_date")
		if batch_end_date and batch_end_date < getdate(end_date):
			end_date = getdate(batch_end_date)

	return end_date
