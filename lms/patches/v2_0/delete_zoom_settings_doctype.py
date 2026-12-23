import frappe


def execute() -> None:
	"""move_zoom_settings has copied the data to LMS Zoom Settings."""
	frappe.delete_doc("DocType", "Zoom Settings", ignore_missing=True, force=True)
