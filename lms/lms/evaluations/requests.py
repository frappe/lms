"""Booking, cancelling and reading evaluations."""

from typing import TypedDict

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import getdate

from lms.lms.doctype.lms_certificate.lms_certificate import evaluates_certificate
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners
from lms.lms.roles import Member


class UpcomingEvaluation(TypedDict):
	name: str
	date: str
	start_time: str
	timezone: str | None
	evaluator_name: str | None
	course_title: str | None
	google_meet_link: str | None


# email-ids: learners may book and read evaluations through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["POST"])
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


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60 * 60, user_based=True)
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
@allow_learners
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


# email-ids: the page may look these up by member through REST again once no user ID is an email.
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_evaluation_outcome(request: str) -> dict:
	"""The evaluation and certificate of a booked request, each for those who may read it,
	found from the request so the page holds no member user ID. `can_grade` and
	`can_issue_certificate` are the rules grade_evaluation and issue_certificate apply."""
	frappe.has_permission("LMS Certificate Request", "read", doc=request, throw=True)
	booking = frappe.db.get_value(
		"LMS Certificate Request",
		request,
		["member", "course", "batch_name", "date", "start_time", "evaluator"],
		as_dict=True,
	)
	key = {
		"member": booking.member,
		"course": booking.course,
		"batch_name": booking.batch_name or ("is", "not set"),
	}
	evaluation = frappe.db.get_value(
		"LMS Certificate Evaluation",
		{**key, "date": booking.date, "start_time": booking.start_time},
		["name", "status", "rating", "summary"],
		as_dict=True,
	)
	certificate = frappe.db.get_value(
		"LMS Certificate", key, ["name", "published", "issue_date", "expiry_date", "template"], as_dict=True
	)
	is_moderator = Member().is_moderator
	user = frappe.session.user
	return {
		"can_grade": is_moderator or booking.evaluator == user,
		"can_issue_certificate": is_moderator
		or evaluates_certificate(booking.course, booking.batch_name, booking.member, user),
		"evaluation": readable("LMS Certificate Evaluation", evaluation),
		"certificate": readable("LMS Certificate", certificate),
	}


def readable(doctype: str, row: frappe._dict | None) -> frappe._dict | None:
	return row if row and can_read(doctype, row.name) else None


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
