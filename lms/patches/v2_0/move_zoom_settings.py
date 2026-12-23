import frappe
from frappe.utils.password import get_decrypted_password


def execute() -> None:
	create_settings()


def create_settings() -> None:
	"""Reads the single's rows directly: the Zoom Settings controller is gone."""
	current_settings = frappe.db.get_singles_dict("Zoom Settings")

	if not int(current_settings.get("enable") or 0):
		return

	member = current_settings.owner
	member_name = frappe.get_value("User", member, "full_name")

	# nosemgrep: lms-exists-then-insert - a one-off patch, run once by migrate, so nothing races it
	if not frappe.db.exists(
		"LMS Zoom Settings",
		{
			"account_name": member_name,
		},
	):
		new_settings = frappe.new_doc("LMS Zoom Settings")
		new_settings.enabled = 1
		new_settings.account_name = member_name
		new_settings.member = member
		new_settings.member_name = member_name
		new_settings.account_id = current_settings.account_id
		new_settings.client_id = current_settings.client_id
		new_settings.client_secret = get_decrypted_password(
			"Zoom Settings", "Zoom Settings", "client_secret", raise_exception=False
		)
		new_settings.insert()
