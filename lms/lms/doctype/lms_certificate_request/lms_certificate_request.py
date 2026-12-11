# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

from datetime import datetime
from functools import cached_property
from typing import TypedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import (
	cint,
	format_date,
	format_time,
	get_datetime,
	get_fullname,
	get_system_timezone,
	get_time,
	getdate,
	now_datetime,
	nowtime,
)
from pypika.terms import LiteralValue

from lms.lms.access.course import (
	can_author_course_or_its_batch,
	check_can_book_evaluation,
	course_or_batch_author_condition,
	render_condition,
)
from lms.lms.evaluations.meetings import book_calendar_event, delete_event, get_unscheduled_evaluations
from lms.lms.evaluations.slots import (
	get_free_grader,
	get_schedulable_graders,
	offers_slot,
	slot_has_started,
)
from lms.lms.locking import locked_count, locked_get_all
from lms.lms.people import can_grade
from lms.lms.roles import Member
from lms.lms.schedule_utils import (
	convert_from_system_timezone,
	format_timezone,
	get_evaluation_display_timezone,
)

# A change to any of these moves the booking: its rules run again and its copies follow.
SLOT_FIELDS = ("evaluator", "date", "start_time", "end_time")
# Set by book_calendar_event alone: drop_calendar_event deletes whatever Event `event` names.
CALENDAR_FIELDS = ("event", "google_meet_link")


class LMSCertificateRequest(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		batch_name: DF.Link | None
		batch_title: DF.Data | None
		course: DF.Link
		course_title: DF.Data | None
		date: DF.Date
		day: DF.Literal["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
		end_time: DF.Time
		evaluator: DF.Link | None
		evaluator_name: DF.Data | None
		event: DF.Link | None
		google_meet_link: DF.Data | None
		member: DF.Link
		member_name: DF.Data | None
		start_time: DF.Time
		status: DF.Literal["Upcoming", "Awaiting Result", "Completed", "Cancelled"]
		timezone: DF.Data | None
	# end: auto-generated types

	def validate(self) -> None:
		self.keep_calendar_fields()
		self.guard_cancellation()
		self.enforce_member_ownership()
		self.enforce_course_membership()
		self.set_evaluator()
		if self.is_new() or any(self.has_value_changed(field) for field in SLOT_FIELDS):
			self.validate_booking()
		elif self.status == "Upcoming" and any(
			self.has_value_changed(field) for field in ("member", "course", "batch_name")
		):
			self.validate_if_existing_requests()
			self.validate_evaluation_end_date()
		self.validate_timezone()

	def keep_calendar_fields(self) -> None:
		stored = self.get_doc_before_save()
		for field in CALENDAR_FIELDS:
			self.set(field, stored.get(field) if stored else None)

	def guard_cancellation(self) -> None:
		"""Staff can set the status directly, so judge the booking as it was stored."""
		stored = self.get_doc_before_save()
		if stored and self.status == "Cancelled" and stored.status != "Cancelled":
			stored.validate_cancellation()

	def validate_cancellation(self) -> None:
		"""A cancelled evaluation leaves the learner's limit, so one already held stays."""
		starts_on = get_datetime(f"{self.date} {self.start_time}")
		if self.status == "Completed" or starts_on <= now_datetime():
			frappe.throw(_("You cannot cancel an evaluation that has already started."))

	@cached_property
	def is_booked_by_staff(self) -> bool:
		return is_request_staff(self)

	def enforce_member_ownership(self) -> None:
		if self.is_booked_by_staff:
			return
		if self.member and self.member != frappe.session.user:
			frappe.throw(
				_("You cannot book an evaluation for another user."),
				frappe.PermissionError,
			)
		self.member = frappe.session.user

	def enforce_course_membership(self) -> None:
		if not self.is_booked_by_staff:
			check_can_book_evaluation(self.course, self.batch_name, self.member)

	def after_insert(self) -> None:
		self.validate_evaluation_limit()
		self.validate_slot_against_committed_rows()
		self.validate_requests_against_committed_rows()
		self.send_notification()

	def validate_evaluation_limit(self) -> None:
		"""Evaluations a learner may book for this course, set where they book it; 0 is no
		limit. Staff book past it to give a learner another try."""
		doctype, name = ("LMS Batch", self.batch_name) if self.batch_name else ("LMS Course", self.course)
		limit = cint(frappe.db.get_value(doctype, name, "max_evaluations"))
		if not limit or self.is_booked_by_staff:
			return
		# Filtered on member alone, so the locking read keeps to that learner's rows.
		bookings = locked_get_all(
			"LMS Certificate Request", {"member": self.member}, ["course", "batch_name", "status"]
		)
		place = (self.course, self.batch_name or None)
		booked = [
			row
			for row in bookings
			if (row.course, row.batch_name or None) == place and row.status != "Cancelled"
		]
		if len(booked) > limit:
			frappe.throw(
				_("You cannot book another evaluation for this course. Evaluations allowed: {0}.").format(
					limit
				)
			)

	def on_update(self) -> None:
		"""A moved slot or a new evaluator reaches the open evaluation and the calendar."""
		if not self.get_doc_before_save() or not any(self.has_value_changed(f) for f in SLOT_FIELDS):
			return
		self.validate_slot_against_committed_rows()
		self.update_open_evaluation()
		if self.event:
			self.drop_calendar_event()
			if frappe.db.get_single_value("LMS Settings", "send_calendar_invite_for_evaluations"):
				frappe.enqueue(book_calendar_event, eval_name=self.name, enqueue_after_commit=True)

	def update_open_evaluation(self) -> None:
		stored = self.get_doc_before_save()
		evaluation = frappe.db.get_value(
			"LMS Certificate Evaluation",
			{
				"member": self.member,
				"course": self.course,
				"batch_name": self.batch_name or ("is", "not set"),
				"date": stored.date,
				"start_time": stored.start_time,
				"status": ("in", ("Pending", "In Progress")),
			},
		)
		if evaluation:
			frappe.db.set_value(
				"LMS Certificate Evaluation",
				evaluation,
				{field: self.get(field) for field in ("evaluator", "date", "start_time", "end_time")},
			)

	def get_free_grader(self) -> str | None:
		return get_free_grader(self.course, self.batch_name, self.date, self.start_time, self.end_time)

	def set_evaluator(self) -> None:
		if not self.evaluator:
			self.evaluator = self.get_free_grader()
		# get_fullname(None) would name the caller, not nobody.
		self.evaluator_name = get_fullname(self.evaluator) if self.evaluator else None

	def validate_booking(self) -> None:
		"""Every rule the slot picker shows, held for every path that books."""
		self.validate_slot_times()
		if self.evaluator and not can_grade(self.evaluator):
			frappe.throw(
				_("{0} can no longer grade, so they can't take this evaluation.").format(self.evaluator_name)
			)
		self.validate_unavailability()
		if not self.is_booked_by_staff and not (
			self.evaluator in get_schedulable_graders(self.course, self.batch_name)
			and offers_slot(self.evaluator, self.day, self.start_time, self.end_time)
		):
			frappe.throw(_("Pick one of the evaluator's slots."))
		self.validate_slot()
		self.validate_if_existing_requests()
		self.validate_evaluation_end_date()

	def validate_slot_times(self) -> None:
		self.day = getdate(self.date).strftime("%A")
		if get_time(self.start_time) >= get_time(self.end_time):
			frappe.throw(_("The evaluation must end after it starts."))
		# The picker's own rule, so every slot it offers can be booked.
		if getdate(self.date) < getdate() or slot_has_started(self.date, self.start_time):
			frappe.throw(_("You cannot schedule evaluations for past slots."))

	def get_evaluator_availability(self) -> frappe._dict:
		if not self.evaluator:
			frappe.throw(_("This course has no evaluator to book."))
		availability = frappe.db.get_value(
			"Evaluator Schedule", self.evaluator, ["unavailable_from", "unavailable_to"], as_dict=True
		)
		if not availability:
			frappe.throw(_("{0} has no evaluation schedule.").format(self.evaluator_name))
		return availability

	def validate_unavailability(self) -> None:
		unavailable = self.get_evaluator_availability()
		if (
			unavailable.unavailable_from
			and unavailable.unavailable_to
			and unavailable.unavailable_from <= getdate(self.date) <= unavailable.unavailable_to
		):
			frappe.throw(
				_(
					"The evaluator of this course is unavailable from {0} to {1}. Please select a date after {1}"
				).format(
					format_date(unavailable.unavailable_from, "medium"),
					format_date(unavailable.unavailable_to, "medium"),
				)
			)

	def validate_slot(self) -> None:
		# One evaluator's bookings run one after the other from here on, which
		# validate_slot_against_committed_rows relies on.
		frappe.db.get_value("Evaluator Schedule", self.evaluator, "name", for_update=True)
		if frappe.db.exists("LMS Certificate Request", self.slot_filters()):
			self.throw_slot_booked()

	def validate_slot_against_committed_rows(self) -> None:
		"""validate_slot reads a snapshot that misses a booking committed while this
		request waited on the evaluator lock. Recheck, with this row in."""
		if locked_count("LMS Certificate Request", self.slot_filters()):
			self.throw_slot_booked()

	def slot_filters(self) -> dict:
		"""Another live booking of the evaluator that overlaps this one."""
		return {
			"evaluator": self.evaluator,
			"date": self.date,
			"status": ["!=", "Cancelled"],
			"start_time": ["<", self.end_time],
			"end_time": [">", self.start_time],
			"name": ["!=", self.name],
		}

	def throw_slot_booked(self) -> None:
		frappe.throw(_("The slot is already booked by another participant."))

	def validate_if_existing_requests(self) -> None:
		"""One evaluation still to come per member and course."""
		if self.is_new():
			# One member's bookings run one after the other from here on, which
			# validate_requests_against_committed_rows relies on.
			frappe.db.get_value("User", self.member, "name", for_update=True)
		filters = {**self.upcoming_filters(), "name": ["!=", self.name]}
		self.refuse_second_upcoming(
			frappe.get_all("LMS Certificate Request", filters, ["date", "start_time"])
		)

	def validate_requests_against_committed_rows(self) -> None:
		"""The same for the one upcoming evaluation, across evaluators."""
		rows = locked_get_all(
			"LMS Certificate Request", self.upcoming_filters(), ["name", "date", "start_time"]
		)
		self.refuse_second_upcoming([row for row in rows if row.name != self.name])

	def upcoming_filters(self) -> dict:
		return {"member": self.member, "course": self.course, "status": "Upcoming"}

	def refuse_second_upcoming(self, others: list[frappe._dict]) -> None:
		for existing in others:
			if get_datetime(f"{existing.date} {existing.start_time}") > now_datetime():
				frappe.throw(
					_("You already have an evaluation on {0} at {1} for the course {2}.").format(
						format_date(existing.date, "medium"),
						format_time(existing.start_time, "short"),
						self.course_title or self.course,
					)
				)

	def validate_evaluation_end_date(self) -> None:
		if not self.batch_name:
			return
		evaluation_end_date = frappe.db.get_value("LMS Batch", self.batch_name, "evaluation_end_date")
		if evaluation_end_date and getdate(self.date) > getdate(evaluation_end_date):
			frappe.throw(
				_("You cannot schedule evaluations after {0}.").format(
					format_date(evaluation_end_date, "medium")
				)
			)

	def validate_timezone(self) -> None:
		"""The zone the stored wall clock is in, never the zone it is shown in.

		date, start_time and end_time are system time: the booking checks and
		mark_past_evals_awaiting_result compare them against now, and create_event hands
		Google Calendar a naive datetime. The display zone comes from the batch or
		course at render time.
		"""
		self.timezone = get_system_timezone()

	def on_trash(self) -> None:
		if self.status == "Upcoming":
			self.drop_calendar_event()

	def cancel_booking(self) -> None:
		"""Cancel an upcoming evaluation and take it off both calendars."""
		if self.status != "Upcoming":
			frappe.throw(_("Only an upcoming evaluation can be cancelled."))
		self.validate_cancellation()
		self.db_set("status", "Cancelled")
		self.drop_calendar_event()

	def drop_calendar_event(self) -> None:
		"""Cancel the meeting on Google, then forget and delete its Event."""
		event = self.event
		self.db_set({"event": None, "google_meet_link": None})
		if event:
			delete_event(event)

	def schedule_meeting(self) -> None:
		"""Put the evaluation on the evaluator's Google Calendar with a Meet link."""
		if self.event and not self.google_meet_link:
			frappe.msgprint(
				_(
					"Calendar event {0} already exists for this evaluation, but Google did not return a Meet link for it. Add the link to that event in Google Calendar."
				).format(self.event)
			)
			return
		book_calendar_event(self.name)

	def send_notification(self) -> None:
		outgoing_email_account = frappe.get_cached_value(
			"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name"
		)
		if outgoing_email_account or frappe.conf.get("mail_login"):
			subject = _("Your evaluation slot has been booked")
			template = "certificate_request_notification"

			# The same instant the learner picked, rendered in the same zone the
			# picker rendered it in. Otherwise the email restates their booking
			# in a clock they never saw.
			timezone = get_evaluation_display_timezone(self.course, self.batch_name)
			date, start_time = convert_from_system_timezone(self.date, self.start_time, timezone)

			args = {
				"course": self.course_title,
				"timezone": format_timezone(timezone, datetime.combine(date, start_time)),
				"date": format_date(date, "medium"),
				"member_name": self.member_name,
				"start_time": format_time(start_time, "short"),
				"evaluator": self.evaluator_name,
			}

			frappe.sendmail(
				recipients=frappe.utils.get_email_address(self.member),
				cc=self.evaluator and frappe.utils.get_email_address(self.evaluator),
				subject=subject,
				template=template,
				args=args,
				header=[subject, "green"],
				retry=3,
			)


READ_PTYPES = ("read", "select", "print")


def is_request_staff(doc: LMSCertificateRequest, user: str | None = None) -> bool:
	"""A Moderator, the saved request's evaluator, or an author of its course or batch.
	A saved request is judged by its stored course and batch, and a save that moves
	it must reach the new ones too."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True
	if doc.is_new():
		return can_author_course_or_its_batch(doc.course, doc.batch_name, user=user)

	stored = frappe.db.get_value(doc.doctype, doc.name, ["course", "batch_name", "evaluator"], as_dict=True)
	if not stored:
		return False
	if stored.evaluator != user and not can_author_course_or_its_batch(
		stored.course, stored.batch_name, user=user
	):
		return False
	if (doc.course, doc.batch_name or None) == (stored.course, stored.batch_name or None):
		return True
	return can_author_course_or_its_batch(doc.course, doc.batch_name, user=user)


class UpcomingEvaluation(TypedDict):
	name: str
	date: str
	start_time: str
	timezone: str | None
	evaluator_name: str | None
	course_title: str | None
	google_meet_link: str | None


# email-ids: learners may book and read evaluations through REST again once no user ID is an email.
@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_upcoming_evaluations(
	courses: list | None = None, batch: str | None = None
) -> list[UpcomingEvaluation]:
	"""The caller's upcoming evaluations, in `courses` or `batch` when given. The
	evaluator is named, not identified."""
	filters = {"member": frappe.session.user, "status": "Upcoming", "date": [">=", getdate()]}
	if courses:
		filters["course"] = ["in", courses]
	if batch:
		filters["batch_name"] = batch
	return frappe.get_all(
		"LMS Certificate Request",
		filters,
		list(UpcomingEvaluation.__annotations__),
		order_by="date asc, start_time asc, name asc",
	)


@frappe.whitelist(methods=["POST"])
def request_evaluation(
	course: str, date: str, start_time: str, end_time: str, batch: str | None = None
) -> str:
	"""Book one of the evaluator's slots for the caller. validate checks the enrollment,
	the payment, the batch and the slot."""
	doc = frappe.get_doc(
		{
			"doctype": "LMS Certificate Request",
			"member": frappe.session.user,
			"course": course,
			"batch_name": batch,
			"date": date,
			"start_time": start_time,
			"end_time": end_time,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - learners hold no create DocPerm; validate books only for the caller
	doc.insert(ignore_permissions=True)
	return doc.name


# email-ids: a learner may cancel through REST once they hold write on their own requests.
@frappe.whitelist(methods=["POST"])
def cancel_evaluation(request: str) -> None:
	"""Cancel an upcoming evaluation. Its member or its staff may call."""
	# Locked, so an event being booked right now is seen, and dropped too.
	doc = frappe.get_doc("LMS Certificate Request", request, for_update=True)
	if doc.member != frappe.session.user:
		doc.check_permission("write")
	doc.cancel_booking()


@frappe.whitelist(methods=["POST"])
def schedule_meeting(request: str) -> None:
	"""Put an evaluation on its evaluator's Google Calendar. The request's staff may call."""
	doc = frappe.get_doc("LMS Certificate Request", request)
	doc.check_permission("write")
	doc.schedule_meeting()


def has_permission(doc: LMSCertificateRequest, ptype: str = "read", user: str | None = None) -> bool:
	"""The member books and reads their own requests; :func:`is_request_staff` runs them."""
	user = user or frappe.session.user
	# validate() fills an empty member with the session user, or refuses another one.
	is_own = doc.member == user or (doc.is_new() and not doc.member)
	if is_own and (doc.is_new() or ptype in READ_PTYPES):
		return True
	return is_request_staff(doc, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`, as SQL."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""

	request = frappe.qb.DocType("LMS Certificate Request")
	member = LiteralValue(frappe.db.escape(user))
	condition = Bracket(
		(request.member == member)
		| (request.evaluator == member)
		| course_or_batch_author_condition(request, user)
	)
	return render_condition(condition)


def schedule_evals() -> None:
	if not frappe.db.get_single_value("LMS Settings", "send_calendar_invite_for_evaluations"):
		return

	for eval_name in get_unscheduled_evaluations():
		# Each request commits on its own, so a later failure cannot roll back the
		# event an earlier one recorded after Google had already sent its invites.
		frappe.db.savepoint("schedule_eval")
		try:
			book_calendar_event(eval_name)
		except Exception:
			frappe.db.rollback(save_point="schedule_eval")
			frappe.log_error(title=f"Could not schedule evaluation {eval_name}")


def mark_past_evals_awaiting_result() -> None:
	"""Hourly: a booking whose time has passed waits for its grade, which marks it Completed."""
	request = frappe.qb.DocType("LMS Certificate Request")
	today = getdate()
	(
		frappe.qb.update(request)
		.set(request.status, "Awaiting Result")
		.where(request.status == "Upcoming")
		.where((request.date < today) | ((request.date == today) & (request.end_time < nowtime())))
	).run()


# email-ids: the page may look these up by member through REST again once no user ID is an email.
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_evaluation_outcome(request: str) -> dict:
	"""The evaluation and certificate of a booked request, for anyone who may read it,
	found from the request so the page holds no member user ID."""
	frappe.has_permission("LMS Certificate Request", "read", doc=request, throw=True)
	booking = frappe.db.get_value(
		"LMS Certificate Request",
		request,
		["member", "course", "batch_name", "date", "start_time"],
		as_dict=True,
	)
	key = {
		"member": booking.member,
		"course": booking.course,
		"batch_name": booking.batch_name or ("is", "not set"),
	}
	return {
		"evaluation": frappe.db.get_value(
			"LMS Certificate Evaluation",
			{**key, "date": booking.date, "start_time": booking.start_time},
			["name", "status", "rating", "summary"],
			as_dict=True,
		),
		"certificate": frappe.db.get_value(
			"LMS Certificate",
			key,
			["name", "published", "issue_date", "expiry_date", "template"],
			as_dict=True,
		),
	}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_evaluation_attempts(request: str) -> list[dict]:
	"""The graded evaluations of a booked request's member for the same course and batch, latest
	first, whoever graded them. For the request's evaluator and Moderators."""
	booking = frappe.db.get_value(
		"LMS Certificate Request", request, ["member", "course", "batch_name", "evaluator"], as_dict=True
	)
	if not booking or not (booking.evaluator == frappe.session.user or Member().is_moderator):
		frappe.throw(_("You are not the evaluator of this request."), frappe.PermissionError)
	return frappe.get_all(
		"LMS Certificate Evaluation",
		{
			"member": booking.member,
			"course": booking.course,
			"batch_name": booking.batch_name or ("is", "not set"),
			"status": ("in", ("Pass", "Fail")),
		},
		["name", "date", "start_time", "status", "rating", "summary", "evaluator_name"],
		order_by="date desc, start_time desc",
	)
