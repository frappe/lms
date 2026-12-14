"""Uploading a course ZIP, in parts when it is large."""

import hashlib
import io
import zipfile
from pathlib import Path

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.utils import cint, get_files_path
from werkzeug.datastructures import FileStorage

from lms.lms.course_transfer.archive import get_file_md5, get_local_file_path
from lms.lms.roles import MODERATOR_ROLES


def get_uploaded_zip_path(file_url: str) -> str:
	"""The path on disk of the uploaded course ZIP at file_url, if the caller may read it.

	Any File row naming this url exactly will do, as for Frappe's own /private/files route. A user
	who uploads bytes that are already stored gets a row under the earlier upload's url."""
	rows = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_folder": 0},
		fields=["name", "file_url"],
		order_by="creation asc",
	)
	matching = [frappe.get_doc("File", row.name) for row in rows if row.file_url == file_url]
	file_doc = next((doc for doc in matching if frappe.has_permission("File", "read", doc=doc)), None)
	if not file_doc:
		frappe.throw(_("Upload the course ZIP again and import it from there."), frappe.PermissionError)

	file_path = get_local_file_path(file_doc)
	if not file_path:
		frappe.throw(_("Invalid ZIP file"))
	# A row's owner can edit its content_hash, which decides whose url an upload of the same bytes
	# gets. Every row at this url must still describe the bytes on disk, the caller's own included.
	on_disk = get_file_md5(file_path)
	if any(doc.content_hash and doc.content_hash != on_disk for doc in matching):
		frappe.throw(
			_("This ZIP can't be imported. Ask your System Manager to check the file."),
			frappe.PermissionError,
		)
	return file_path


@frappe.whitelist(methods=["POST"])
def upload_zip() -> dict | None:
	"""Save a course archive (System Manager) or a SCORM package (course builders) as a private File.

	upload_file refuses a ZIP from anyone without desk access, which is every LMS
	role, so the people who build courses could not upload either."""
	frappe.only_for([*MODERATOR_ROLES, "LMS Instructor"])
	upload = frappe.request.files.get("file")
	if not upload or not (upload.filename or "").lower().endswith(".zip"):
		frappe.throw(_("Please upload a ZIP file."))

	content = read_upload_chunk(upload)
	if content is None:
		return None
	if not zipfile.is_zipfile(io.BytesIO(content)):
		frappe.throw(_("This file is not a valid ZIP archive."))

	# Inserted under the caller's own File permissions; File applies the size limit.
	file = frappe.get_doc(
		{"doctype": "File", "file_name": upload.filename, "is_private": 1, "content": content}
	).insert()
	return file.as_dict()


def read_upload_chunk(upload: FileStorage) -> bytes | None:
	"""Buffer one chunk as frappe.handler.upload_file does. Returns the whole file after the last chunk."""
	current_chunk = cint(frappe.form_dict.chunk_index)
	total_chunks = cint(frappe.form_dict.total_chunk_count) or 1
	total_file_size = cint(frappe.form_dict.total_file_size)
	check_upload_size(total_file_size)

	temp_path = get_chunk_temp_path(upload.filename)
	with temp_path.open("ab" if current_chunk > 0 else "wb") as f:
		f.seek(cint(frappe.form_dict.chunk_byte_offset))
		f.write(upload.stream.read())

	uploaded_size = temp_path.stat().st_size
	try:
		check_upload_size(uploaded_size)
	except MaxFileSizeReachedError:
		temp_path.unlink()
		raise

	if uploaded_size < total_file_size or current_chunk != total_chunks - 1:
		return None
	content = temp_path.read_bytes()
	temp_path.unlink()
	return content


# shortcut: copies frappe.handler.get_chunk_temp_path and frappe.storage.upload.check_declared_size,
# which Frappe before November 2026 lacks; call those once LMS requires a Frappe that has them.
def get_chunk_temp_path(filename: str) -> Path:
	"""Private buffer for an unfinished chunked upload, not shared across users."""
	key = hashlib.sha256(f"{frappe.session.user}:1:{filename}".encode()).hexdigest()[:32]
	return Path(get_files_path(f".temp-{key}", is_private=1))


def check_upload_size(size: int) -> None:
	max_file_size = get_max_file_size()
	if size > max_file_size:
		frappe.throw(
			_("File size exceeded the maximum allowed size of {0} MB").format(max_file_size / 1048576),
			exc=MaxFileSizeReachedError,
		)
