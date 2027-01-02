# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

from datetime import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, get_time, getdate, nowdate, nowtime

from lms.lms.utils import (
	convert_from_system_timezone,
	format_timezone,
	get_evaluation_display_timezone,
	get_evaluator,
)


class CourseEvaluator(Document):
	def validate(self):
		self.validate_evaluator_role()
		self.validate_time_slots()
		self.validate_unavailability()

	def on_trash(self):
		# Direct row delete, not User.remove_roles: see validate_evaluator_role.
		frappe.db.delete("Has Role", {"parent": self.evaluator, "role": "Batch Evaluator"})
		frappe.clear_cache(user=self.evaluator)

	def validate_evaluator_role(self):
		"""Being a Course Evaluator *is* holding the Batch Evaluator role.

		Written as a Has Role row rather than `User.add_roles`, which saves the
		whole User document: whenever the session user cannot write User docs
		(every portal Moderator, since LMS only grants them list access), the save
		is dropped and the role silently never lands, leaving an evaluator who
		cannot open their own schedule. lms.lms.api.save_evaluator_role writes
		the row directly for the same reason.
		"""
		if frappe.db.exists("Has Role", {"parent": self.evaluator, "role": "Batch Evaluator"}):
			return

		role = frappe.new_doc("Has Role")
		role.update(
			{
				"parent": self.evaluator,
				"parenttype": "User",
				"parentfield": "roles",
				"role": "Batch Evaluator",
			}
		)
		role.insert(ignore_permissions=True)
		frappe.clear_cache(user=self.evaluator)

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


@frappe.whitelist()
def get_schedule(course: str, batch: str = None):
	# Only for someone who may book it: the booking's own rule, asked before there is one.
	frappe.new_doc(
		"LMS Certificate Request", course=course, batch_name=batch, member=frappe.session.user
	).enforce_course_membership()
	evaluator = get_evaluator(course, batch)
	start_date = nowdate()
	end_date = get_schedule_range_end_date(start_date, batch)
	all_slots = get_all_slots(evaluator, start_date, end_date)
	booked_slots = get_booked_slots(evaluator, start_date, end_date)
	available = remove_booked_slots(all_slots, booked_slots)
	return group_slots_by_display_date(available, get_evaluation_display_timezone(course, batch))


def get_all_slots(evaluator, start_date, end_date):
	schedule = get_evaluator_schedule(evaluator)
	time_off = get_evaluator_availability(evaluator)
	all_slots = []
	current_date = getdate(start_date)
	end_date = getdate(end_date)

	while current_date <= end_date:
		if is_time_off(time_off, current_date):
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
	LMSCertificateRequest.validate_if_existing_requests books against, so a slot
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


def offers_slot(evaluator, date, start_time, end_time) -> bool:
	"""Whether the evaluator's weekly schedule has this exact slot, as get_schedule offers it."""
	day = getdate(date).strftime("%A")
	wanted = (get_time(start_time), get_time(end_time))
	return any(
		slot.day == day and (get_time(slot.start_time), get_time(slot.end_time)) == wanted
		for slot in get_evaluator_schedule(evaluator)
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
	"""Leave out each slot a booking overlaps, as LMSCertificateRequest.slot_filters refuses it."""
	return [
		slot
		for slot in all_slots
		if not any(
			slot.date == booked.date
			and slot.start_time < booked.end_time
			and slot.end_time > booked.start_time
			for booked in booked_slots
		)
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


def is_time_off(time_off, date) -> bool:
	return bool(
		time_off.unavailable_from
		and time_off.unavailable_to
		and time_off.unavailable_from <= date <= time_off.unavailable_to
	)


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
