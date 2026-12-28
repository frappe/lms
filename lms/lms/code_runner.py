"""The switch that makes programming exercises read-only."""

import frappe
from frappe import _

# While this is on, no run is scored, no submission is saved, and no exercise can be added to a
# lesson or a batch.
# Keep in sync with RUNS_PAUSED in frontend/src/pages/ProgrammingExercises/exerciseRunFlow.ts.
RUNS_PAUSED = True


def refuse_paused_runs() -> None:
	"""Stop any request that scores or submits code while runs are paused."""
	if RUNS_PAUSED:
		frappe.throw(_("Programming exercises are read-only for now. Code cannot be run or submitted."))


def refuse_added_exercises(added: set) -> None:
	"""Stop a lesson or batch save that adds an exercise while runs are paused.
	`added` holds the (assessment type, name) pairs the save adds."""
	if RUNS_PAUSED and any(doctype == "LMS Programming Exercise" for doctype, _name in added):
		frappe.throw(_("Programming exercises cannot be added for now."))
