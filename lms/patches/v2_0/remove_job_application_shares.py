import frappe


def execute() -> None:
	"""Job posters read applications through LMS methods now. The read share each
	application gave its job's poster let them read the applicant's user ID over REST."""
	frappe.db.delete("DocShare", {"share_doctype": "LMS Job Application"})
