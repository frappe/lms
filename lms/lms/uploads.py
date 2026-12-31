import os

import frappe
from frappe.core.doctype.file.file import File
from frappe.model.document import Document
from frappe.utils import cint
from frappe.utils.user import is_website_user

STAFF_ROLES = {"Moderator", "Course Creator", "Batch Evaluator"}
# A learner's public picture has one of these extensions and starts with one of these bytes.
PICTURE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
PICTURE_STARTS = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")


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


def is_learner_only(user: str | None = None) -> bool:
	"""A Website User with no staff role. The staff roles open no Desk, so the user type alone
	does not tell a learner from a course creator."""
	user = user or frappe.session.user
	return bool(is_website_user(user)) and not STAFF_ROLES & set(frappe.get_roles(user))


def keep_learner_upload_private(doc: Document, method: str | None = None) -> None:
	"""File before_insert and before_validate: a learner's file is private by whatever route it comes
	or changes. Only lms.lms.utils.validate_image makes one public."""
	if doc.is_folder or cint(doc.is_private) or doc.is_remote_file or doc.flags.shown_to_everyone:
		return
	if not is_learner_only():
		return
	if method == "before_insert":
		# Frappe has written the public file by now, or it names a stored file: then it keeps
		# `original_content`, and nothing new is public.
		if doc.flags.new_file and "original_content" not in doc.flags:
			os.remove(doc.get_full_path())
			doc.is_private = 1
			doc.file_url = ""
			doc.save_file(content=doc.content)
	elif not doc.is_new() and doc.has_value_changed("is_private"):
		doc.is_private = 1


def is_picture(file: File) -> bool:
	"""Whether the file is served as a PNG, JPEG, GIF or WebP and starts as one of them."""
	# The URL is the name the file is served under; a row's owner can change `file_name`.
	for name in (file.file_url, file.file_name):
		if os.path.splitext(name or "")[1].lower() not in PICTURE_EXTENSIONS:
			return False
	# nosemgrep: security.frappe-security-file-traversal - the path is the File row's own, which Frappe checks
	with open(file.get_full_path(), "rb") as stored:
		start = stored.read(12)
	return start.startswith(PICTURE_STARTS) or (start[:4] == b"RIFF" and start[8:] == b"WEBP")
