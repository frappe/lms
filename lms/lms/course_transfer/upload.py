"""Uploading a course ZIP, in parts when it is large."""

import io
import zipfile

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from lms.lms.course_transfer.archive import get_file_md5, get_local_file_path
from lms.lms.roles import MODERATOR_ROLES, Role
from lms.lms.uploads import get_upload_content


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
# About 5 GB an hour in 25 MB chunks, so several 1 GB packages fit in one go.
@rate_limit(limit=200, seconds=60 * 60, user_based=True)
def upload_zip() -> dict | None:
	"""Save a course archive (System Manager) or a SCORM package (course builders) as a private File.

	upload_file refuses a ZIP from anyone without desk access, which is every LMS
	role, so the people who build courses could not upload either. Once
	frappe/lms#3557 gives LMS roles desk access, upload_file takes a ZIP and this can go.

	Takes chunks like lms.lms.uploads.upload_file. Every chunk but the last returns None."""
	frappe.only_for([*MODERATOR_ROLES, Role.INSTRUCTOR])
	upload = frappe.request.files.get("file")
	if not upload or not (upload.filename or "").lower().endswith(".zip"):
		frappe.throw(_("Please upload a ZIP file."))

	content = get_upload_content(upload)
	if content is None:
		return None
	if not zipfile.is_zipfile(io.BytesIO(content)):
		frappe.throw(_("This file is not a valid ZIP archive."))

	# Inserted under the caller's own File permissions; File applies the size limit.
	file = frappe.get_doc(
		{"doctype": "File", "file_name": upload.filename, "is_private": 1, "content": content}
	).insert()
	return file.as_dict()
