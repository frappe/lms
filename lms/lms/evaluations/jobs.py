"""Scheduled jobs of evaluations."""

import frappe
from frappe.utils import getdate, nowtime

from lms.lms.evaluations.meetings import book_calendar_event, get_unscheduled_evaluations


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


def clear_expired_time_off() -> None:
	"""Daily: time off that ended before today no longer blocks anything."""
	evaluator = frappe.qb.DocType("Evaluator Schedule")
	(
		frappe.qb.update(evaluator)
		.set(evaluator.unavailable_from, None)
		.set(evaluator.unavailable_to, None)
		.where(evaluator.unavailable_to < getdate())
	).run()
