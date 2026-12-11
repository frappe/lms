import frappe

from lms.lms.users.signup import USERNAME_COPIES


def execute() -> None:
	"""replace_email_usernames renamed users without their copies, so links to their profiles broke."""
	user = frappe.qb.DocType("User")
	for doctype in USERNAME_COPIES:
		copy = frappe.qb.DocType(doctype)
		(
			frappe.qb.update(copy)
			.join(user)
			.on(user.name == copy.member)
			.set(copy.member_username, user.username)
			.where(user.username.isnotnull())
		).run()
