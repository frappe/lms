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

from lms.lms.learner_methods import allow_learners
from lms.lms.roles import Member

# The last chunk reads the whole file into the worker's memory, so it is capped
# below max_file_size.
UPLOAD_MAX_SIZE = 1024 * 1024 * 1024


def uploads_through_frappe() -> bool:
	"""Whether the caller's files go to Frappe's upload_file. It keys its chunk buffer by user and
	checks the size per chunk from v17, and refuses learners an MP3, WAV or WebP on any version."""
	return cint(frappe.__version__.split(".")[0]) >= 17 and not Member().is_learner_only


@allow_learners
@frappe.whitelist(methods=["POST"])
# About 5 GB an hour in 25 MB chunks.
@rate_limit(limit=200, seconds=60 * 60, user_based=True)
def upload_file() -> Document | None:
	"""Frappe's upload_file in chunks, for learners and for Frappe before v17. Takes the same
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

	file = frappe.get_doc(
		{
			"doctype": "File",
			"attached_to_doctype": form.doctype,
			"attached_to_name": form.docname,
			"attached_to_field": form.fieldname,
			"folder": form.folder or "Home",
			"file_name": upload.filename,
			# A learner's file is private; lms.lms.files.validate_image publishes a profile picture.
			"is_private": 1 if Member().is_learner_only else cint(form.is_private),
			"content": content,
		}
	)
	# As Frappe's upload_file does from v17, so an app that scans or moves files sees these too.
	for hook in frappe.get_hooks("after_file_upload"):
		# nosemgrep: frappe-codeinjection-eval - the name comes from an installed app's hooks.py, never the request
		file = frappe.call(hook, doc=file)
	return file.insert()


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


def remove_unfinished_uploads() -> None:
	"""Daily: delete the buffers of uploads that got no chunk for a day."""
	oldest = time.time() - 24 * 60 * 60
	for buffer in Path(frappe.get_site_path("private", "files")).glob(".upload-*"):
		# Its last chunk may remove one meanwhile.
		with suppress(FileNotFoundError):
			if buffer.stat().st_mtime < oldest:
				buffer.unlink()


def check_upload_size(size: int) -> None:
	limit = min(get_max_file_size(), UPLOAD_MAX_SIZE)
	if size > limit:
		frappe.throw(
			_("File size exceeded the maximum allowed size of {0} MB").format(limit // 1048576),
			MaxFileSizeReachedError,
		)
