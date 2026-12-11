import frappe

from lms.lms.users.signup import set_username


def execute() -> None:
	"""Usernames are public, and short names used to get one built from the email. Staff
	name each other by username, so a user Frappe left without one gets one too."""
	for row in frappe.get_all("User", fields=["name", "email", "username"]):
		if row.username and row.username != (row.email or "").replace("@", "").replace(".", ""):
			continue
		user = frappe.get_doc("User", row.name)
		user.username = ""
		set_username(user)
		user.db_set("username", user.username, update_modified=False)
