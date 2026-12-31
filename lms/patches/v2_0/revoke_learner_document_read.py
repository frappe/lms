import frappe


def revoke(doctypes: list[str]) -> None:
	"""Learners read these records through LMS methods. Take the document read back on
	sites with their own permission rows too."""
	for doctype in doctypes:
		rows = {"parent": doctype, "role": "LMS Student", "permlevel": 0}
		if frappe.db.exists("Custom DocPerm", rows):
			frappe.db.delete("Custom DocPerm", rows)
			frappe.clear_cache(doctype=doctype)
