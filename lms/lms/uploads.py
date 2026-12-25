import hashlib
import time
from contextlib import suppress
from pathlib import Path

import frappe
from frappe import _
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.handler import check_write_permission
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import cint
from frappe.utils.file_manager import get_max_file_size
from werkzeug.datastructures import FileStorage

# The last chunk reads the whole file into the worker's memory, so it is capped
# below max_file_size.
UPLOAD_MAX_SIZE = 1024 * 1024 * 1024
ABANDONED_AFTER_SECONDS = 60 * 60


def frappe_takes_upload_chunks() -> bool:
	"""Frappe's upload_file keys its chunk buffer by user and checks the size per chunk from v17."""
	return cint(frappe.__version__.split(".")[0]) >= 17


@frappe.whitelist(methods=["POST"])
# About 5 GB an hour in 25 MB chunks.
@rate_limit(limit=200, seconds=60 * 60, user_based=True)
def upload_file() -> Document | None:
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
	content = get_upload_content(upload)
	if content is None:
		return None

	return frappe.get_doc(
		{
			"doctype": "File",
			"attached_to_doctype": form.doctype,
			"attached_to_name": form.docname,
			"attached_to_field": form.fieldname,
			"folder": form.folder or "Home",
			"file_name": upload.filename,
			"is_private": cint(form.is_private),
			"content": content,
		}
	).insert()


def get_upload_content(upload: FileStorage) -> bytes | None:
	"""The whole uploaded file, or None while chunks are still to come.

	A large file comes in chunks (`chunk_index`, `total_chunk_count`,
	`chunk_byte_offset`, `total_file_size`), so no request goes over the web
	server's body limit. A file is at most 1 GB, or max_file_size when lower."""
	if frappe.form_dict.get("chunk_index") is None:
		content = upload.stream.read()
		check_upload_size(len(content))
		return content
	return append_chunk(upload)


def append_chunk(upload: FileStorage) -> bytes | None:
	"""Append one chunk to the caller's buffer. Returns the whole file after the last chunk.

	A chunk is written at its own offset, so a retried chunk replaces itself."""
	form = frappe.form_dict
	chunk_index, offset = cint(form.chunk_index), cint(form.chunk_byte_offset)
	key = hashlib.sha256(f"{frappe.session.user}:{upload.filename}".encode()).hexdigest()[:32]
	buffer = upload_buffers_folder() / f".upload-{key}"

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


def check_upload_size(size: int) -> None:
	limit = min(get_max_file_size(), UPLOAD_MAX_SIZE)
	if size > limit:
		frappe.throw(
			_("File size exceeded the maximum allowed size of {0} MB").format(limit // 1048576),
			MaxFileSizeReachedError,
		)


def upload_buffers_folder() -> Path:
	return Path(frappe.get_site_path("private", "files"))


def remove_abandoned_upload_buffers() -> None:
	"""Delete chunk buffers whose upload has had no new chunk for an hour."""
	cutoff = time.time() - ABANDONED_AFTER_SECONDS
	for buffer in upload_buffers_folder().glob(".upload-*"):
		# The last chunk may unlink it meanwhile.
		with suppress(FileNotFoundError):
			if buffer.stat().st_mtime < cutoff:
				buffer.unlink()
