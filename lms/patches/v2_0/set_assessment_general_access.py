import frappe

from lms.lms.access.assessment_placements import ASSESSMENT_DOCTYPES
from lms.lms.access.sharing import RESTRICTED


def execute() -> None:
	"""Existing assessments stay Restricted: their readers were already only their authors
	and the staff of the courses and batches placing them, so "All staff" would widen."""
	for doctype in ASSESSMENT_DOCTYPES:
		table = frappe.qb.DocType(doctype)
		(
			frappe.qb.update(table)
			.set(table.general_access, RESTRICTED)
			.where(table.general_access.isnull() | (table.general_access == ""))
		).run()
