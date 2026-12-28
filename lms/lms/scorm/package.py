"""LMS SCORM Package records: one per upload, extracted in a background job, released
when no chapter links it any more."""

import zipfile

import frappe
from frappe import _
from frappe.database.database import savepoint
from frappe.model import delete_doc as frappe_delete_doc
from frappe.model.document import Document
from frappe.utils.synchronization import filelock

from lms.lms.roles import Member
from lms.lms.scorm import storage
from lms.lms.scorm.manifest import read_manifest

DOCTYPE = "LMS SCORM Package"
SUPERSEDED_HOURS = 24


def attach(course: str, file_name: str | None, current: str | None = None) -> str:
	"""The package a chapter links after its author posts `file_name`: the current one when
	the file is unchanged, else a new record. A re-upload never touches another package."""
	if not isinstance(file_name, str) or not file_name:
		frappe.throw(_("Please attach a SCORM package before saving this chapter."))
	if current and frappe.db.get_value(DOCTYPE, current, "package_file") == file_name:
		return current

	# Learners get the extracted files, and deleting the chapter deletes the ZIP, so a new
	# package must be the author's own upload.
	file = frappe.get_doc("File", file_name)
	file.check_permission("read")
	if file.owner != frappe.session.user and not Member().is_moderator:
		frappe.throw(_("Upload the SCORM package yourself to use it."), frappe.PermissionError)
	# The central directory is checked now, so a hostile archive is refused in this request.
	with storage.local_copy(file_name) as path, storage.open_archive(path) as archive:
		storage.check_archive(archive)
	# Only this creates packages, so no client sets a file, status or launch path of its own.
	# nosemgrep: lms-unjustified-ignore-permissions - upsert_chapter checks the course's authors; the file is checked above
	package = frappe.get_doc(
		{"doctype": DOCTYPE, "course": course, "package_file": file_name, "status": "Processing"}
	).insert(ignore_permissions=True)
	enqueue_processing(package.name, after_commit=True)
	return package.name


def enqueue_processing(package: str, after_commit: bool = False) -> None:
	frappe.enqueue(
		"lms.lms.scorm.package.process",
		queue="long",
		timeout=storage.MAX_SECONDS + 300,
		job_id=f"lms-scorm:{package}",
		deduplicate=True,
		enqueue_after_commit=after_commit,
		package=package,
	)


def process(package: str) -> None:
	"""Background job: extract the ZIP and read its manifest, or record why that failed."""
	doc = frappe.get_doc(DOCTYPE, package)
	with filelock(f"lms-scorm-{package}", timeout=storage.MAX_SECONDS):
		if storage.is_extracted(package):
			# A rebuild that already ran, or a folder the migration moved in.
			doc.db_set({"status": "Ready", "error": None})
			return
		try:
			values = extract(doc)
		except (frappe.ValidationError, zipfile.BadZipFile) as e:
			doc.db_set({"status": "Failed", "error": str(e)})
			return
		except Exception:
			# An OSError names a path on the server, so only the log holds it.
			frappe.log_error(f"SCORM package {package} could not be extracted")
			doc.db_set({"status": "Failed", "error": _("The package could not be extracted.")})
			return
	doc.db_set({**values, "status": "Ready", "error": None})


def extract(doc: Document) -> dict:
	"""Extract `doc`'s ZIP into its folder and return what its manifest says."""
	if not doc.package_file or not frappe.db.exists("File", doc.package_file):
		frappe.throw(_("The package's ZIP file is missing."))
	with storage.local_copy(doc.package_file) as path:
		sha256 = storage.hash_file(path)[0]
		if doc.sha256 and doc.sha256 != sha256:
			frappe.throw(_("The package's ZIP file has changed since it was uploaded."))
		with storage.open_archive(path) as archive:
			staging = storage.extract(archive, doc.name)
	try:
		manifest = read_package_manifest(staging, doc.launch_path)
		storage.commit(staging, doc.name)
	except BaseException:
		storage.discard(staging)
		raise
	expanded_bytes, file_count = storage.get_folder_stats(doc.name)
	return {**manifest, "sha256": sha256, "expanded_bytes": expanded_bytes, "file_count": file_count}


def read_package_manifest(folder: str, launch_path: str | None) -> dict:
	"""What the manifest in `folder` says. A package that has its launch path, as the migration
	stored it, keeps it and plays even when its manifest cannot be read."""
	try:
		manifest = read_manifest(folder)
	except frappe.ValidationError:
		if not launch_path:
			raise
		frappe.clear_last_message()
		return {}
	if launch_path:
		del manifest["launch_path"], manifest["manifest_path"]
	return manifest


def is_linked_elsewhere(package: str, chapter: str) -> bool:
	return bool(frappe.db.exists("Course Chapter", {"scorm": package, "name": ["!=", chapter]}))


def release(package: str | None, chapter: str) -> None:
	"""Drop `package` and, after commit, its folder, unless a chapter other than `chapter` links it."""
	if not package or is_linked_elsewhere(package, chapter):
		return
	delete(package, chapter)


def supersede(package: str | None, chapter: str, replaced_by: str) -> None:
	"""Keep a package `chapter` replaced for SUPERSEDED_HOURS, so player tabs already open on it
	keep working; remove_superseded deletes it after that. One another chapter links stays as is."""
	if package and not is_linked_elsewhere(package, chapter):
		frappe.db.set_value(DOCTYPE, package, {"status": "Superseded", "replaced_by": replaced_by})


def remove_superseded() -> None:
	"""Daily: delete Superseded packages older than SUPERSEDED_HOURS that no chapter links."""
	cutoff = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-SUPERSEDED_HOURS)
	for name in frappe.get_all(DOCTYPE, {"status": "Superseded", "modified": ["<", cutoff]}, pluck="name"):
		if not frappe.db.exists("Course Chapter", {"scorm": name}):
			replaced_by = frappe.db.get_value(DOCTYPE, name, "replaced_by")
			chapter = replaced_by and frappe.db.get_value("Course Chapter", {"scorm": replaced_by})
			delete(name, chapter or None)


def delete(package: str, chapter: str | None = None) -> None:
	"""Drop the record, the ZIP if this package owns it and nothing links it, and, after
	commit, its folder."""
	package_file, owner = frappe.db.get_value(DOCTYPE, package, ["package_file", "owner"]) or (None, None)
	frappe.db.delete(DOCTYPE, package)
	storage.remove_after_commit(package)
	if not package_file or not is_own_zip(package_file, owner, package, chapter):
		return
	if frappe.db.exists(DOCTYPE, {"package_file": package_file}):
		return
	if frappe.db.exists("Course Chapter", {"scorm_package": package_file}):
		return
	if is_file_linked(package_file):
		return
	# The attach-field check still runs; a File it refuses stays.
	with savepoint(catch=frappe.LinkExistsError):
		# nosemgrep: lms-unjustified-ignore-permissions - the package's own upload, checked by is_own_zip; the caller was allowed to drop the package
		frappe.delete_doc("File", package_file, ignore_permissions=True, ignore_missing=True)


def is_file_linked(package_file: str) -> bool:
	"""Whether another document links `package_file`. Checked before delete_doc, whose File
	on_trash queues the bytes' removal before its own link check can refuse."""
	file = frappe.get_doc("File", package_file)
	muted = frappe.flags.mute_messages
	frappe.flags.mute_messages = True
	try:
		frappe_delete_doc.check_if_doc_is_linked(file)
		frappe_delete_doc.check_if_doc_is_dynamically_linked(file)
	except frappe.LinkExistsError:
		return True
	finally:
		frappe.flags.mute_messages = muted
	return False


def is_own_zip(package_file: str, owner: str | None, package: str, chapter: str | None) -> bool:
	"""Whether the package's owner uploaded `package_file` for it: unattached, or attached
	to this package or its chapter."""
	file = frappe.db.get_value(
		"File", package_file, ["owner", "attached_to_doctype", "attached_to_name"], as_dict=True
	)
	if not file or file.owner != owner:
		return False
	attached_to = (file.attached_to_doctype or None, file.attached_to_name or None)
	return attached_to in {(None, None), (DOCTYPE, package), ("Course Chapter", chapter)}


def ensure_extracted(package: frappe._dict) -> str:
	"""The status to show for `package`, queueing a rebuild when its folder is gone, as after
	a restore: site backups keep the ZIP, not the extracted folder."""
	if package.status != "Ready" or storage.is_extracted(package.name):
		return package.status
	if not package.package_file:
		return "Missing"
	enqueue_processing(package.name)
	return "Processing"


def rebuild_missing() -> None:
	"""after_migrate: queue a rebuild for every Ready package whose folder is gone."""
	if not frappe.db.table_exists(DOCTYPE):
		return
	for package in frappe.get_all(DOCTYPE, {"status": "Ready"}, ["name", "status", "package_file"]):
		ensure_extracted(package)
