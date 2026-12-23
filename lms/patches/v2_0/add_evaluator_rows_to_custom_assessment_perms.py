import frappe

from lms.lms.roles import Role
from lms.patches.v2_0.reconcile_custom_docperm_permlevels import add_missing_custom_docperm

DOCTYPES = ("LMS Quiz", "LMS Question", "LMS Assignment", "LMS Programming Exercise")


def execute() -> None:
	"""Evaluators now author assessments. A customised permission set replaces the shipped rows,
	so add the shipped Evaluator rows to a set that has none at permlevel 0. Runs before
	revoke_learner_docperms, whose copy of the learner row is not the Evaluator's own."""
	for doctype in DOCTYPES:
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": Role.EVALUATOR, "permlevel": 0}):
			continue
		for permlevel in frappe.get_all(
			"DocPerm", {"parent": doctype, "role": Role.EVALUATOR}, pluck="permlevel"
		):
			add_missing_custom_docperm(doctype, Role.EVALUATOR, permlevel)
		frappe.clear_cache(doctype=doctype)
