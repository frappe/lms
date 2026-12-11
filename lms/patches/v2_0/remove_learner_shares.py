import frappe
from frappe.modules.utils import get_module_list

from lms.lms.roles import STAFF_ROLES


def execute() -> None:
	"""Learners read LMS records only through LMS methods. A share hands the whole record
	over REST, `owner` and `modified_by` included, past every permission hook; earlier
	patches shared enrollments and certificates with their learner."""
	doctypes = frappe.get_all("DocType", {"module": ("in", get_module_list("lms"))}, pluck="name")
	staff = frappe.get_all("Has Role", {"role": ("in", STAFF_ROLES), "parenttype": "User"}, pluck="parent")
	share = frappe.qb.DocType("DocShare")
	(
		frappe.qb.from_(share)
		.delete()
		.where(share.share_doctype.isin(doctypes))
		.where((share.everyone == 1) | share.user.notin(staff or [""]))
	).run()
