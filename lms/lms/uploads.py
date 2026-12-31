import frappe
from frappe.core.doctype.file.file import File
from frappe.model.document import Document


def insert_upload(values: dict) -> File:
	"""Insert a File from its bytes, not from the address of a stored file."""
	file = frappe.get_doc({"doctype": "File", **values})
	file.flags.is_upload = True
	return file.insert()


def keep_own_copy_of_upload(doc: Document, method: str | None = None) -> None:
	"""File before_insert: a lesson or question file that another user uploaded first gets its own
	copy of the bytes. Frappe gives it that file's address, and an address belongs to its first
	uploader."""
	if not (doc.flags.is_upload or is_request_upload()):
		return
	if not doc.is_private or not doc.content or doc.is_remote_file:
		return
	if doc.attached_to_doctype and doc.attached_to_doctype not in ("Course Lesson", "LMS Question"):
		return
	if get_first_uploader(doc.file_url) not in (None, frappe.session.user):
		doc.save_file(content=doc.content, ignore_existing_file_check=True)


def is_request_upload() -> bool:
	"""Whether Frappe's upload_file received the bytes, and not the address of a stored file."""
	return bool(getattr(frappe.local, "uploaded_file", None)) and not frappe.local.uploaded_file_url


def get_first_uploader(file_url: str) -> str | None:
	rows = frappe.get_all(
		"File", {"file_url": file_url}, ["file_url", "owner"], order_by="creation asc, name asc"
	)
	# The column ignores case.
	return next((row.owner for row in rows if row.file_url == file_url), None)
