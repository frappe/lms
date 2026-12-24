from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from lms.install import load_install_data


def execute() -> None:
	"""Only an install created User.open_to, so a site older than it has none, and profiles read it."""
	fields = load_install_data("custom_field.json")["User"]
	create_custom_fields(
		{"User": [field for field in fields if field["fieldname"] == "open_to"]}, update=False
	)
