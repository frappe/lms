import frappe
from pypika.terms import Bracket

from lms.lms.users.signup import USERNAME_COPIES


def execute() -> None:
	"""replace_email_usernames renamed users without their copies, so links to their profiles broke.
	A correlated subquery, not UPDATE ... JOIN, which only MariaDB has."""
	user = frappe.qb.DocType("User")
	for doctype in USERNAME_COPIES:
		copy = frappe.qb.DocType(doctype)
		username = frappe.qb.from_(user).select(user.username).where(user.name == copy.member)
		with_username = frappe.qb.from_(user).select(user.name).where(user.username.isnotnull())
		frappe.qb.update(copy).set(copy.member_username, Bracket(username)).where(
			copy.member.isin(with_username)
		).run()
