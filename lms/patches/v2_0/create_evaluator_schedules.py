import frappe

from lms.lms.doctype.evaluator_schedule.evaluator_schedule import ensure_evaluator_schedule
from lms.lms.roles import Role


def execute() -> None:
	"""Every current holder of the evaluator role gets a schedule, as a new grant does."""
	holders = frappe.get_all(
		"Has Role", {"role": Role.EVALUATOR, "parenttype": "User"}, pluck="parent", distinct=True
	)
	for user in holders:
		if frappe.db.exists("User", user):
			ensure_evaluator_schedule(user)
