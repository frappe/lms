# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

from datetime import datetime

import frappe
from frappe import _
from frappe.integrations.doctype.google_calendar.google_calendar import (
	delete_event_from_google_calendar,
)
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.query_builder import Bracket
from frappe.utils import (
	add_to_date,
	cint,
	format_date,
	format_time,
	get_datetime,
	get_email_address,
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
	course_or_batch_author_condition,
	render_condition,
)
from lms.lms.doctype.course_evaluator.course_evaluator import get_free_grader
from lms.lms.locking import locked_count
from lms.lms.roles import Member, get_email_addresses
from lms.lms.utils import (
	convert_from_system_timezone,
	format_timezone,
	get_evaluation_display_timezone,
	get_membership,
)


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
		status: DF.Literal["Upcoming", "Completed", "Cancelled"]
		timezone: DF.Data | None
	# end: auto-generated types

	def validate(self):
		self.enforce_member_ownership()
		self.enforce_course_membership()
		self.set_evaluator()
		self.validate_unavailability()
		self.validate_slot()
		self.validate_if_existing_requests()
		self.validate_evaluation_end_date()
		self.validate_timezone()

	def enforce_member_ownership(self):
		if is_request_staff(self):
			return
		if self.member and self.member != frappe.session.user:
			frappe.throw(
				_("You cannot book an evaluation for another user."),
				frappe.PermissionError,
			)
		self.member = frappe.session.user

	def enforce_course_membership(self):
		"""A learner books an evaluation only for a course they are enrolled in."""
		if is_request_staff(self):
			return
		membership = get_membership(self.course, self.member)
		if not membership:
			frappe.throw(_("You are not enrolled in this course."), frappe.PermissionError)
		if self.batch_name:
			self.enforce_batch_membership()
			return
		course = frappe.db.get_value(
			"LMS Course", self.course, ["evaluation", "paid_certificate"], as_dict=True
		)
		if not course.evaluation:
			frappe.throw(_("This course has no evaluation."), frappe.PermissionError)
		if course.paid_certificate and not membership.purchased_certificate:
			frappe.throw(_("Buy the certificate before you book its evaluation."), frappe.PermissionError)

	def enforce_batch_membership(self):
		"""The batch's own rules apply to the booking, so it must be the learner's batch."""
		enrolled = frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch_name, "member": self.member})
		if not enrolled or not batch_offers_course(self.batch_name, self.course):
			frappe.throw(_("You are not enrolled in this course through this batch."), frappe.PermissionError)
		if not frappe.db.get_value("LMS Batch", self.batch_name, "evaluation"):
			frappe.throw(_("This batch has no evaluation."), frappe.PermissionError)

	def get_evaluation_limit(self) -> int:
		"""Evaluations a learner may book for this course, set where they book it; 0 is no
		limit. Staff book past it to give a learner another try."""
		if PRIVILEGED_ROLES & set(frappe.get_roles()):
			return 0
		doctype, name = ("LMS Batch", self.batch_name) if self.batch_name else ("LMS Course", self.course)
		return cint(frappe.db.get_value(doctype, name, "max_evaluations"))

	def lock_member_bookings(self):
		"""One member's bookings for a course queue on their enrollment, so the count after
		an insert sees every booking that got in before it."""
		if self.is_new() and self.get_evaluation_limit():
			filters = {"course": self.course, "member": self.member}
			frappe.db.get_value("LMS Enrollment", filters, "name", for_update=True)

	def validate_evaluation_limit(self):
		limit = self.get_evaluation_limit()
		if not limit:
			return
		# Filtered on member alone, so the locking read keeps to that learner's rows.
		bookings = locked_get_all(
			"LMS Certificate Request", {"member": self.member}, ["course", "batch_name", "status"]
		)
		booked = [
			row
			for row in bookings
			if row.course == self.course
			and (row.batch_name or None) == (self.batch_name or None)
			and row.status != "Cancelled"
		]
		if len(booked) > limit:
			frappe.throw(
				_("You cannot book another evaluation for this course. Evaluations allowed: {0}.").format(
					limit
				)
			)

	def guard_cancellation(self):
		"""Staff can set the status directly, so judge the booking as it was stored."""
		stored = self.get_doc_before_save()
		if stored and self.status == "Cancelled" and stored.status != "Cancelled":
			stored.validate_cancellation()

	def validate_cancellation(self):
		"""A cancelled evaluation leaves the learner's limit, so one already held stays."""
		starts_on = get_datetime(f"{self.date} {self.start_time}")
		if self.status == "Completed" or starts_on <= now_datetime():
			frappe.throw(_("You cannot cancel an evaluation that has already started."))

	def after_insert(self):
		self.validate_evaluation_limit()
		self.validate_slot_against_committed_rows()
		self.send_notification()

	def get_free_grader(self):
		return get_free_grader(self.course, self.batch_name, self.date, self.start_time, self.end_time)

	def set_evaluator(self):
		if not self.evaluator:
			self.evaluator = self.get_free_grader()
		# get_fullname(None) would name the caller, not nobody.
		self.evaluator_name = get_fullname(self.evaluator) if self.evaluator else None

	def validate_unavailability(self):
		if self.evaluator:
			unavailable = frappe.db.get_value(
				"Course Evaluator",
				self.evaluator,
				["unavailable_from", "unavailable_to"],
				as_dict=1,
			)
			if (
				unavailable.unavailable_from
				and unavailable.unavailable_to
				and getdate(self.date) >= unavailable.unavailable_from
				and getdate(self.date) <= unavailable.unavailable_to
			):
				frappe.throw(
					_(
						"The evaluator of this course is unavailable from {0} to {1}. Please select a date after {1}"
					).format(
						format_date(unavailable.unavailable_from, "medium"),
						format_date(unavailable.unavailable_to, "medium"),
					)
				)

	def validate_slot(self):
		if self.evaluator:
			# One evaluator's bookings run one after the other from here on, which
			# validate_slot_against_committed_rows relies on. Their Course Evaluator row,
			# not the User row every request of theirs writes; User only if it is gone.
			if not frappe.db.get_value("Course Evaluator", self.evaluator, "name", for_update=True):
				frappe.db.get_value("User", self.evaluator, "name", for_update=True)

		if frappe.db.exists("LMS Certificate Request", self.slot_filters()):
			self.throw_slot_booked()

	def validate_slot_against_committed_rows(self):
		"""validate_slot reads a snapshot that misses a booking committed while this
		request waited on the evaluator lock. Recheck, with this row in."""
		if locked_count("LMS Certificate Request", self.slot_filters()):
			self.throw_slot_booked()

	def slot_filters(self):
		return {
			"evaluator": self.evaluator,
			"date": self.date,
			"status": ["!=", "Cancelled"],
			"start_time": self.start_time,
			"member": ["!=", self.member],
		}

	def throw_slot_booked(self):
		frappe.throw(_("The slot is already booked by another participant."))

	def validate_if_existing_requests(self):
		existing_requests = frappe.get_all(
			"LMS Certificate Request",
			{
				"member": self.member,
				"course": self.course,
				"name": ["!=", self.name],
				"status": "Upcoming",
			},
			["date", "start_time", "course"],
		)

		for req in existing_requests:
			if (
				req.date == getdate(self.date)
				or getdate() < getdate(req.date)
				or (getdate() == getdate(req.date) and get_time(nowtime()) < get_time(req.start_time))
			):
				course_title = frappe.db.get_value("LMS Course", req.course, "title")
				frappe.throw(
					_("You already have an evaluation on {0} at {1} for the course {2}.").format(
						format_date(req.date, "medium"),
						format_time(req.start_time, "short"),
						course_title,
					)
				)
		if getdate() == getdate(self.date) and get_time(self.start_time) < get_time(nowtime()):
			frappe.throw(_("You cannot schedule evaluations for past slots."))

	def validate_evaluation_end_date(self):
		if self.batch_name:
			evaluation_end_date = frappe.db.get_value("LMS Batch", self.batch_name, "evaluation_end_date")

			if evaluation_end_date:
				if getdate(self.date) > getdate(evaluation_end_date):
					frappe.throw(
						_("You cannot schedule evaluations after {0}.").format(
							format_date(evaluation_end_date, "medium")
						)
					)

	def validate_timezone(self):
		"""The zone the stored wall clock is in, never the zone it is shown in.

		date, start_time and end_time are system time: validate_if_existing_requests
		and mark_eval_as_completed compare them against nowtime(), and create_event
		hands Google Calendar a naive datetime. Derived, not accepted from the
		client, so the field cannot come to disagree with what is stored beside it.
		The display zone comes from the batch or course at render time.
		"""
		self.timezone = get_system_timezone()

	def send_notification(self):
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
				recipients=[get_email_address(self.member)],
				cc=[get_email_address(self.evaluator)],
				subject=subject,
				template=template,
				args=args,
				header=[subject, "green"],
				retry=3,
			)


READ_PTYPES = ("read", "select", "print")


def is_request_staff(doc, user: str | None = None) -> bool:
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


# v17: learners may book and read evaluations through REST again once user IDs are not emails.
@frappe.whitelist(methods=["GET", "POST"])
def get_upcoming_evaluations(courses: list | None = None, batch: str | None = None) -> list[dict]:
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
		# `member` is the caller's own, which cancel_evaluation checks.
		[
			"name",
			"date",
			"start_time",
			"timezone",
			"evaluator_name",
			"course_title",
			"google_meet_link",
			"member",
			"member_name",
		],
		order_by="date asc, name asc",
	)


@frappe.whitelist(methods=["POST"])
def request_evaluation(
	course: str, date: str, start_time: str, end_time: str, day: str, batch: str | None = None
) -> str:
	"""Book an evaluation slot for the caller. validate checks the enrollment, the
	evaluator's availability and the slot."""
	doc = frappe.get_doc(
		{
			"doctype": "LMS Certificate Request",
			"member": frappe.session.user,
			"course": course,
			"batch_name": batch,
			"date": date,
			"start_time": start_time,
			"end_time": end_time,
			"day": day,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own request; validate checks it
	doc.insert(ignore_permissions=True)
	return doc.name


def has_permission(doc, ptype="read", user=None):
	"""The member books and reads their own requests; :func:`is_request_staff` runs them."""
	user = user or frappe.session.user
	# validate() fills an empty member with the session user, or refuses another one.
	is_own = doc.member == user or (doc.is_new() and not doc.member)
	if is_own and (doc.is_new() or ptype in READ_PTYPES):
		return True
	return is_request_staff(doc, user)


def get_permission_query_conditions(user=None):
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


def schedule_evals():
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


def get_unscheduled_evaluations() -> list[str]:
	return frappe.get_all(
		"LMS Certificate Request",
		{
			"creation": [">=", add_to_date(get_datetime(), hours=-5)],
			"event": ["is", "not set"],
			"google_meet_link": ["is", "not set"],
			"status": "Upcoming",
		},
		pluck="name",
	)


@frappe.whitelist(methods=["POST"])
def setup_calendar_event(eval_name: str):
	evaluation = frappe.db.get_value(
		"LMS Certificate Request",
		eval_name,
		["name", "member", "member_name", "evaluator", "date", "start_time", "end_time"],
		as_dict=1,
	)

	is_member = evaluation.member == frappe.session.user
	if not is_member and not is_request_staff(frappe.get_doc("LMS Certificate Request", eval_name)):
		frappe.throw(
			_("You do not have permission to set up calendar events for this evaluation."),
			frappe.PermissionError,
		)

	event, google_meet_link = frappe.db.get_value(
		"LMS Certificate Request", eval_name, ["event", "google_meet_link"]
	)
	if event and not google_meet_link:
		frappe.msgprint(
			_(
				"Calendar event {0} already exists for this evaluation, but Google did not return a Meet link for it. Add the link to that event in Google Calendar."
			).format(event)
		)
		return

	book_calendar_event(eval_name)


def book_calendar_event(eval_name: str):
	"""The request records its Event before Google is called and commits right
	after, so the Event is the marker that stops a second set of invites. Requests
	scheduled before the Event was recorded have only their Meet link."""
	evaluation = get_locked_evaluation(eval_name)
	if evaluation.event or evaluation.google_meet_link:
		return

	# Frappe pushes an Event to Google only with push_to_google_calendar on. Without it
	# the Event below would mark the request scheduled with no invite ever sent.
	calendar = frappe.db.get_value(
		"Google Calendar",
		{"user": evaluation.evaluator, "enable": 1, "push_to_google_calendar": 1},
		"name",
	)
	if not calendar:
		return

	event = create_event(evaluation)
	frappe.db.set_value("LMS Certificate Request", eval_name, "event", event.name)
	add_participants(evaluation, event)
	try:
		update_meeting_details(evaluation, event, calendar)
		frappe.db.commit()
	except Exception:
		cancel_google_event(event)
		raise


def get_locked_evaluation(eval_name: str):
	fields = [
		"name",
		"member",
		"member_name",
		"evaluator",
		"date",
		"start_time",
		"end_time",
		"event",
		"google_meet_link",
	]
	return frappe.db.get_value("LMS Certificate Request", eval_name, fields, as_dict=1, for_update=True)


def cancel_google_event(event: Document):
	"""Google sent the invites before the request could keep its Event, so a failure
	past that point would leave a live meeting nothing points at."""
	if not event.google_calendar_event_id:
		return

	try:
		delete_event_from_google_calendar(event)
	except Exception:
		# Reported on its own so it cannot mask the error that triggered the cleanup.
		frappe.log_error(title=f"Could not cancel Google Calendar event {event.name}")


def create_event(evaluation: dict):
	event = frappe.get_doc(
		{
			"doctype": "Event",
			"subject": f"Evaluation of {evaluation.member_name}",
			"starts_on": f"{evaluation.date} {evaluation.start_time}",
			"ends_on": f"{evaluation.date} {evaluation.end_time}",
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the Event belongs to the evaluation, and learners may not create Events
	event.insert(ignore_permissions=True)
	return event


def add_participants(evaluation: dict, event: Document):
	participants = [evaluation.member, evaluation.evaluator]
	for participant in participants:
		email = get_email_address(participant)
		contact_name = frappe.db.get_value("Contact", {"email_id": email}, "name")
		frappe.get_doc(
			{
				"doctype": "Event Participants",
				"reference_doctype": "Contact",
				"reference_docname": contact_name,
				"email": email,
				"parent": event.name,
				"parenttype": "Event",
				"parentfield": "event_participants",
			}
		).save()


def update_meeting_details(evaluation: dict, event: Document, calendar: str):
	event.reload()
	event.update(
		{
			"sync_with_google_calendar": 1,
			"add_video_conferencing": 1,
			"google_calendar": calendar,
		}
	)

	# nosemgrep: lms-unjustified-ignore-permissions - same Event, written for the evaluation
	event.save(ignore_permissions=True)
	event.reload()
	frappe.db.set_value(
		"LMS Certificate Request", evaluation.name, "google_meet_link", event.google_meet_link
	)


@frappe.whitelist()
def create_lms_certificate_evaluation(source_name: str, target_doc: dict = None):
	frappe.only_for(["Moderator", "Batch Evaluator", "System Manager"])
	doc = get_mapped_doc(
		"LMS Certificate Request",
		source_name,
		{"LMS Certificate Request": {"doctype": "LMS Certificate Evaluation"}},
		target_doc,
	)
	return doc


def mark_eval_as_completed():
	requests = frappe.get_all(
		"LMS Certificate Request",
		{
			"status": "Upcoming",
			"date": ["<=", getdate()],
		},
		["name", "end_time", "date"],
	)

	for req in requests:
		if req.date < getdate():
			frappe.db.set_value("LMS Certificate Request", req.name, "status", "Completed")
		elif req.date == getdate() and get_time(req.end_time) < get_time(nowtime()):
			frappe.db.set_value("LMS Certificate Request", req.name, "status", "Completed")
