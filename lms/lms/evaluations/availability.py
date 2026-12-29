"""An evaluator's weekly hours and time off, and the slots learners can book."""

from typing import Any

import frappe
from frappe import _
from frappe.utils import get_fullname, get_system_timezone, get_time, getdate, nowdate

from lms.lms.access.course import check_can_book_evaluation
from lms.lms.access.site import limit_to_visible_users
from lms.lms.doctype.evaluator_schedule.evaluator_schedule import (
	EvaluatorSchedule,
	ensure_evaluator_schedule,
	validate_slot_time,
)
from lms.lms.evaluations.google_calendar import get_evaluator_calendar, is_google_calendar_enabled
from lms.lms.evaluations.slots import (
	get_open_slots,
	get_schedulable_graders,
	get_schedule_range_end_date,
	group_slots_by_display_date,
)
from lms.lms.learner_methods import allow_learners
from lms.lms.roles import MODERATOR_ROLES, STAFF_ROLES, Member, Role
from lms.lms.schedule_utils import format_timezone, get_evaluation_display_timezone


# A search_link query, which Frappe calls by its dotted path.
@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def search_evaluators(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
) -> list[tuple[str, str]]:
	"""A Link picker's Evaluator Schedules as (username, full name), matched on the full name or
	username. The records are named by user ID, which is the email for users created before Frappe v17."""
	frappe.only_for(STAFF_ROLES)
	EvaluatorSchedule = frappe.qb.DocType("Evaluator Schedule")
	User = frappe.qb.DocType("User")
	pattern = f"%{txt}%"
	query = (
		frappe.qb.from_(EvaluatorSchedule)
		.join(User)
		.on(User.name == EvaluatorSchedule.evaluator)
		.select(User.username, User.full_name)
		.where((User.enabled == 1) & User.username.isnotnull())
		.where(User.full_name.like(pattern) | User.username.like(pattern))
		.orderby(User.full_name)
		.limit(page_len)
		.offset(start)
	)
	return limit_to_visible_users(query).run()


@allow_learners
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


@frappe.whitelist(methods=["GET"])
def get_evaluator_details(evaluator: str) -> dict:
	"""An evaluator's slots, unavailability and calendar state, for themselves or a Moderator."""
	# Same rule as the writes: your own, or anyone's if you are a Moderator. A
	# role check alone let any LMS Evaluator read every other evaluator's
	# schedule, unavailability and calendar. The profile page's redirect is
	# client-side, so it stops nobody calling the endpoint directly.
	evaluator = enforce_evaluator_access(evaluator)

	# Reading must not write: the record is created on the first save of hours.
	if frappe.db.exists("Evaluator Schedule", {"evaluator": evaluator}):
		doc = frappe.get_doc("Evaluator Schedule", evaluator)
	else:
		doc = frappe.new_doc("Evaluator Schedule")
		doc.evaluator = evaluator

	return {
		"slots": doc.as_dict(),
		"calendar": get_evaluator_calendar(evaluator),
		"google_enabled": is_google_calendar_enabled(),
		# Says whether the empty state links to Google Settings or asks for an admin.
		"can_configure_google": bool(frappe.has_permission("Google Settings", "write")),
		# Evaluator Slot holds bare wall-clock times and the whole booking
		# pipeline reads them as system time, so the editor has to say so.
		"timezone": format_timezone(get_system_timezone()),
		# schedule_evals only puts bookings on the evaluator's calendar when this is on.
		"evaluation_invites": bool(
			frappe.db.get_single_value("LMS Settings", "send_calendar_invite_for_evaluations")
		),
		"can_configure_invites": bool(frappe.has_permission("LMS Settings", "write")),
	}


EVALUATOR_ROLES = [Role.EVALUATOR, *MODERATOR_ROLES]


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
	themselves and reach the write path, which provisions an Evaluator Schedule and its role."""
	frappe.only_for(EVALUATOR_ROLES)
	return check_evaluator_access(validate_evaluator_name(evaluator))


def check_evaluator_access(evaluator: str) -> str:
	if evaluator != frappe.session.user and not Member().is_moderator:
		frappe.throw(_("You can only see or change your own availability."), frappe.PermissionError)

	if not frappe.db.exists("User", evaluator):
		frappe.throw(_("Evaluator {0} not found").format(evaluator), frappe.DoesNotExistError)

	# Only an LMS Evaluator grades, so nobody else has availability to keep.
	if Role.EVALUATOR not in frappe.get_roles(evaluator):
		frappe.throw(
			_("{0} doesn't have the Evaluator role, so they have no availability to set.").format(
				get_fullname(evaluator)
			),
			frappe.PermissionError,
			title=_("Not an evaluator"),
		)

	return evaluator


def get_owned_evaluator_doc(evaluator: str, create: bool = False) -> EvaluatorSchedule:
	"""Resolve the caller's own availability for a write; naming anyone else,
	a Moderator included, is refused. `create` only on save, after its
	arguments are validated."""
	evaluator = validate_evaluator_name(evaluator)
	if evaluator != frappe.session.user:
		frappe.throw(_("You can only change your own availability."), frappe.PermissionError)
	frappe.only_for(EVALUATOR_ROLES)
	evaluator = check_evaluator_access(evaluator)

	if not create and not frappe.db.exists("Evaluator Schedule", evaluator):
		frappe.throw(
			_("{0} has no availability set up yet.").format(get_fullname(evaluator)), frappe.DoesNotExistError
		)
	return ensure_evaluator_schedule(evaluator)


def validate_unavailability_date(value: str | None) -> str | None:
	"""Clearing a date is legitimate; an unparseable one must not reach the
	Date column, where it fails at SQL time."""
	if value is None or (isinstance(value, str) and not value.strip()):
		return None

	if not isinstance(value, str):
		frappe.throw(_("A date is required."))

	try:
		getdate(value.strip())
	except (frappe.ValidationError, OverflowError):
		frappe.throw(_("{0} is not a valid date.").format(value))

	return value.strip()


EVALUATOR_MAX_SLOTS = 100


def validate_schedule_row(row: dict[str, str], position: int) -> dict:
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
) -> dict[str, Any]:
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

	doc = get_owned_evaluator_doc(frappe.session.user, create=True)
	doc.schedule = []
	for row in rows:
		doc.append("schedule", row)
	doc.unavailable_from = unavailable_from
	doc.unavailable_to = unavailable_to
	# nosemgrep: lms-unjustified-ignore-permissions - caller's own record only (get_owned_evaluator_doc on session user); evaluators have no Evaluator Schedule write permission
	doc.save(ignore_permissions=True)
	return get_evaluator_details(frappe.session.user)
