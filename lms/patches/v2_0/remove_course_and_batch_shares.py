import frappe

from lms.lms.access.sharing import SHARED_THROUGH_PEOPLE


def execute() -> None:
	"""People decides who works on a course or batch and on its learners' records. A share
	grants the same past every permission hook and stays when the person leaves People."""
	frappe.db.delete("DocShare", {"share_doctype": ("in", SHARED_THROUGH_PEOPLE)})
