import frappe
from frappe.modules.utils import get_module_list
from frappe.permissions import AUTOMATIC_ROLES

from lms.lms.roles import Role


def execute() -> None:
	"""Learners read LMS records only through LMS methods. A share hands the whole record
	over REST, `owner` and `modified_by` included, past every permission hook; earlier
	patches shared enrollments and certificates with their learner. Only learners lose them,
	as `Member.is_learner_only` asks: anyone with another role that opens Desk keeps theirs."""
	doctypes = frappe.get_all("DocType", {"module": ("in", get_module_list("lms"))}, pluck="name")
	desk_roles = set(frappe.get_all("Role", {"desk_access": 1}, pluck="name")) - {
		*AUTOMATIC_ROLES,
		Role.STUDENT,
	}
	share = frappe.qb.DocType("DocShare")
	has_role = frappe.qb.DocType("Has Role")
	works_in_desk = (
		frappe.qb.from_(has_role)
		.select(has_role.parent)
		.where(has_role.parenttype == "User")
		.where(has_role.role.isin(list(desk_roles) or [""]))
	)
	(
		frappe.qb.from_(share)
		.delete()
		.where(share.share_doctype.isin(doctypes))
		.where((share.everyone == 1) | share.user.notin(works_in_desk))
	).run()
