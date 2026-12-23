import frappe
from frappe.utils.password import set_encrypted_password


def execute() -> None:
	"""The Unsplash key became a Password field; move the clear-text key into __Auth."""
	key = frappe.db.get_single_value("LMS Settings", "unsplash_access_key")
	if not key or set(key) == {"*"}:
		return
	set_encrypted_password("LMS Settings", "LMS Settings", key, "unsplash_access_key")
	frappe.db.set_single_value("LMS Settings", "unsplash_access_key", "*" * len(key))
