import hashlib
import os
from mimetypes import guess_type
from pathlib import Path

import frappe
from frappe import _
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.core.doctype.file.file import File
from frappe.core.doctype.file.utils import get_file_name
from frappe.handler import ALLOWED_MIMETYPES, check_write_permission
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, get_files_path
from frappe.utils.file_manager import get_max_file_size
from frappe.utils.user import is_website_user

from lms.lms.people import STAFF_SITE_ROLES

# The last chunk reads the whole file into the worker's memory, so it is capped
# below max_file_size.
UPLOAD_MAX_SIZE = 1024 * 1024 * 1024
# A learner's public picture has one of these extensions and starts with one of these bytes.
PICTURE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
PICTURE_STARTS = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")


def frappe_takes_upload_chunks() -> bool:
	"""Frappe's upload_file keys its chunk buffer by user and checks the size per chunk from v17."""
	return cint(frappe.__version__.split(".")[0]) >= 17


@frappe.whitelist(methods=["POST"])
# About 5 GB an hour in 25 MB chunks.
@rate_limit(limit=200, seconds=60 * 60, user_based=True)
def upload_file():
	"""Frappe's upload_file in chunks, for Frappe versions before 17. Takes the same
	`doctype`, `docname`, `fieldname`, `folder` and `is_private`, and the chunk fields
	of `get_upload_content`."""
	if frappe.session.user == "Guest":
		raise frappe.PermissionError

	form = frappe.form_dict
	check_write_permission(form.doctype, form.docname)
	upload = frappe.request.files.get("file")
	if not upload:
		frappe.throw(_("Please choose a file to upload."))
	# LMS roles have no desk access yet, so they get upload_file's list of types.
	# Drop this with the desk access that frappe/lms#3557 gives them.
	if not frappe.get_cached_doc("User", frappe.session.user).has_desk_access():
		if guess_type(upload.filename or "")[0] not in ALLOWED_MIMETYPES:
			frappe.throw(_("You can only upload JPG, PNG, GIF, PDF, TXT, CSV or Microsoft documents."))

	content = get_upload_content(upload)
	if content is None:
		return None

	return insert_upload(
		{
			"attached_to_doctype": form.doctype,
			"attached_to_name": form.docname,
			"attached_to_field": form.fieldname,
			"folder": form.folder or "Home",
			"file_name": upload.filename,
			# A learner's file is private; lms.lms.utils.validate_image publishes a profile picture.
			"is_private": 1 if is_learner_only() else cint(form.is_private),
			"content": content,
		}
	)


def insert_upload(values: dict) -> File:
	"""Insert a File with its own copy of the bytes when another user uploaded the same ones first:
	Frappe gives it that file's address, and an address belongs to its first uploader."""
	content = values["content"]
	file = frappe.get_doc({"doctype": "File", **values}).insert()
	if file.is_private and not is_first_uploader(file.file_url):
		file.save_file(content=content, ignore_existing_file_check=True)
		file.db_set({"file_url": file.file_url, "file_name": file.file_name}, update_modified=False)
	return file


def is_first_uploader(file_url: str) -> bool:
	rows = frappe.get_all(
		"File", {"file_url": file_url}, ["file_url", "owner"], order_by="creation asc, name asc"
	)
	# The column ignores case.
	return next((row.owner for row in rows if row.file_url == file_url), None) == frappe.session.user


def get_upload_content(upload) -> bytes | None:
	"""The whole uploaded file, or None while chunks are still to come.

	A large file comes in chunks (`chunk_index`, `total_chunk_count`,
	`chunk_byte_offset`, `total_file_size`), so no request goes over the web
	server's body limit. A file is at most 1 GB, or max_file_size when lower."""
	if frappe.form_dict.get("chunk_index") is None:
		content = upload.stream.read()
		check_upload_size(len(content))
		return content
	return append_chunk(upload)


def append_chunk(upload) -> bytes | None:
	"""Append one chunk to the caller's buffer. Returns the whole file after the last chunk.

	A chunk is written at its own offset, so a retried chunk replaces itself."""
	form = frappe.form_dict
	chunk_index, offset = cint(form.chunk_index), cint(form.chunk_byte_offset)
	key = hashlib.sha256(f"{frappe.session.user}:{upload.filename}".encode()).hexdigest()[:32]
	buffer = Path(frappe.get_site_path("private", "files", f".upload-{key}"))

	if chunk_index == 0:
		buffer.write_bytes(b"")
	if not buffer.exists() or buffer.stat().st_size < offset:
		frappe.throw(_("Part of the upload is missing. Please upload the file again."))

	with buffer.open("r+b") as file:
		file.truncate(offset)
		file.seek(offset)
		file.write(upload.stream.read())

	try:
		check_upload_size(max(buffer.stat().st_size, cint(form.total_file_size)))
	except MaxFileSizeReachedError:
		buffer.unlink()
		raise
	if chunk_index < cint(form.total_chunk_count) - 1:
		return None

	content = buffer.read_bytes()
	buffer.unlink()
	return content


def check_upload_size(size: int):
	limit = min(get_max_file_size(), UPLOAD_MAX_SIZE)
	if size > limit:
		frappe.throw(
			_("File size exceeded the maximum allowed size of {0} MB").format(limit // 1048576),
			MaxFileSizeReachedError,
		)


def is_learner_only(user: str | None = None) -> bool:
	"""A Website User with no staff role. The staff roles open no Desk on this version, so the
	user type alone does not tell a learner from a course creator."""
	user = user or frappe.session.user
	return bool(is_website_user(user)) and not set(STAFF_SITE_ROLES) & set(frappe.get_roles(user))


def keep_learner_upload_private(doc: Document, method: str | None = None) -> None:
	"""File before_validate: a learner's file is private, whatever the request asked for, so only
	the learner and the people who can read the document it is attached to can open it.
	Only lms.lms.utils.validate_image makes one public: a picture saved in a field that everyone
	sees, such as a profile image.

	upload_file stores a learner's file as private from the start. This covers the other ways
	to a File: Frappe's upload_file, another app's, and a later change of the row."""
	if doc.is_folder or cint(doc.is_private) or doc.is_remote_file or doc.flags.shown_to_everyone:
		return
	if not is_learner_only():
		return
	if not doc.is_new():
		if doc.has_value_changed("is_private"):
			doc.is_private = 1
		return
	if not is_only_row_of_uploaded_file(doc):
		return
	# Frappe stored the bytes as public in before_insert, before any hook of an app runs.
	doc.is_private = 1
	take_name_free_in_both_folders(doc)
	doc.handle_is_private_changed()


def is_only_row_of_uploaded_file(doc: Document) -> bool:
	"""Whether this request uploaded the file and no other row has it. A row that only names a
	stored file publishes nothing new, and moving a file that other rows use breaks them."""
	request = getattr(frappe.local, "request", None)
	if not doc.file_url or not (request and request.files):
		return False
	return not frappe.db.exists("File", {"file_url": doc.file_url, "name": ("!=", doc.name)})


def is_picture(file: Document) -> bool:
	"""Whether the stored file is served as a PNG, JPEG, GIF or WebP and starts as one of them."""
	# The URL is the name the file is served under; a row's owner can change `file_name`.
	for name in (file.file_url, file.file_name):
		if name and os.path.splitext(name.split("?")[0])[1].lower() not in PICTURE_EXTENSIONS:
			return False
	if not file.file_url or not os.path.exists(file.get_full_path()):
		return False
	content = file.get_content() or b""
	start = (content.encode() if isinstance(content, str) else content)[:12]
	if start.startswith(b"RIFF"):
		return start[8:12] == b"WEBP"
	return start.startswith(PICTURE_STARTS)


def take_name_free_in_both_folders(doc: Document) -> tuple[str, str] | None:
	"""Rename the stored file when the folder it moves to has its name already. Frappe keeps a
	name free in the file's own folder only, and refuses the move when the other one has it.

	`doc.is_private` is the new value. Returns the new and the old path of a renamed file."""
	name = doc.file_url.split("/")[-1]
	if not os.path.exists(get_files_path(name, is_private=cint(doc.is_private))):
		return None
	free_name = get_file_name(name)
	while any(os.path.exists(get_files_path(free_name, is_private=private)) for private in (0, 1)):
		free_name = get_file_name(name)
	old_path = get_files_path(name, is_private=not cint(doc.is_private))
	new_path = get_files_path(free_name, is_private=not cint(doc.is_private))
	if not os.path.exists(old_path):
		# Nothing to rename; Frappe reports the missing file when it moves it.
		return None
	os.rename(old_path, new_path)
	doc.file_url = doc.file_url[: -len(name)] + free_name
	return new_path, old_path
