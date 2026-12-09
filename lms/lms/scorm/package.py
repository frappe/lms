"""LMS SCORM Package records: one per upload, extracted in a background job, released
when no chapter links it any more."""

import os
import posixpath
import zipfile
from urllib.parse import unquote
from xml.etree.ElementTree import Element

import frappe
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring
from frappe import _
from frappe.database.database import savepoint
from frappe.model import delete_doc as frappe_delete_doc
from frappe.model.document import Document
from frappe.utils.synchronization import filelock

from lms.lms.roles import Member
from lms.lms.scorm import storage

DOCTYPE = "LMS SCORM Package"
MANIFEST = "imsmanifest.xml"
MAX_MANIFEST_BYTES = 5 * 1024 * 1024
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
	package = frappe.get_doc(
		{"doctype": DOCTYPE, "course": course, "package_file": file_name, "status": "Processing"}
	).insert()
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
		except (frappe.ValidationError, zipfile.BadZipFile, OSError) as e:
			doc.db_set({"status": "Failed", "error": str(e)})
			return
		except Exception:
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
		# A rebuild keeps the launch path it had, as the migration stored it.
		manifest = {} if doc.launch_path else read_manifest(staging)
		storage.commit(staging, doc.name)
	except BaseException:
		storage.discard(staging)
		raise
	expanded_bytes, file_count = storage.get_folder_stats(doc.name)
	return {**manifest, "sha256": sha256, "expanded_bytes": expanded_bytes, "file_count": file_count}


def read_manifest(root: str) -> dict:
	"""The launch path, version, mastery score and launch data of the shallowest manifest."""
	manifest_path = find_manifest(root)
	if not manifest_path:
		frappe.throw(_("The package has no {0}.").format(MANIFEST))
	path = os.path.realpath(os.path.join(root, manifest_path))
	if os.path.commonpath((os.path.realpath(root), path)) != os.path.realpath(root):
		frappe.throw(_("The manifest must be inside the package."))
	if os.path.getsize(path) > MAX_MANIFEST_BYTES:
		frappe.throw(_("The package's manifest is too large."))
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - resolved inside the package above
	with open(path, "rb") as f:
		manifest = parse_manifest(f.read())

	launch_path = join_launch_path(posixpath.dirname(manifest_path), manifest.pop("href"))
	if not os.path.isfile(os.path.join(root, unquote(launch_path.split("?")[0].split("#")[0]))):
		frappe.throw(_("The launch file {0} is not in the package.").format(frappe.bold(launch_path)))
	return {**manifest, "manifest_path": manifest_path, "launch_path": launch_path}


def find_manifest(root: str) -> str | None:
	"""The shallowest imsmanifest.xml, the first by path among equals."""
	found = [
		os.path.relpath(os.path.join(folder, MANIFEST), root).replace(os.sep, "/")
		for folder, _dirs, files in os.walk(root)
		if MANIFEST in files
	]
	return min(found, key=lambda path: (path.count("/"), path), default=None)


def join_launch_path(folder: str, href: str) -> str:
	path, mark, rest = href.partition("?") if "?" in href else href.partition("#")
	joined = posixpath.normpath(posixpath.join(folder, path))
	if joined.startswith(("../", "/")) or joined == "..":
		frappe.throw(_("The launch file must be inside the package."))
	return joined + mark + rest


def parse_manifest(xml: bytes) -> dict:
	"""defusedxml refuses entities and external references, so a manifest can neither read
	files nor expand without bound."""
	try:
		root = fromstring(xml)
	except (DefusedXmlException, ParseError) as e:
		frappe.throw(
			_("The package's manifest could not be read: {0}").format(frappe.utils.escape_html(str(e)))
		)
	item, resource = find_launch(root)
	if resource is None:
		frappe.throw(_("The package's manifest names no launch file."))
	return {
		"href": resource.get("href"),
		"scorm_version": get_scorm_version(root),
		"mastery_score": get_mastery_score(item),
		"data_from_lms": child_text(item, "datafromlms"),
	}


def find_launch(root: Element) -> tuple[Element | None, Element | None]:
	"""The first item of the default organization and its resource; else the first SCO."""
	resources = {r.get("identifier"): r for r in descendants(root, "resource") if r.get("href")}
	organizations = next(iter(descendants(root, "organizations")), None)
	default = organizations.get("default") if organizations is not None else None
	organization_list = descendants(root, "organization")
	chosen = next((o for o in organization_list if o.get("identifier") == default), None)
	for item in descendants(chosen if chosen is not None else root, "item"):
		if item.get("identifierref") in resources:
			return item, resources[item.get("identifierref")]
	sco = next((r for r in resources.values() if (attribute(r, "scormtype") or "").lower() == "sco"), None)
	return None, sco


def get_scorm_version(root: Element) -> str:
	version = child_text(root, "schemaversion", deep=True) or ""
	if "2004" in version or "1.3" in version:
		return "2004"
	return "1.2" if "1.2" in version else "Unknown"


def get_mastery_score(item: Element | None) -> float:
	"""SCORM 1.2 masteryscore, or a 2004 primary objective's minNormalizedMeasure, out of 100;
	0 when there is none."""
	if item is None:
		return 0
	score = child_text(item, "masteryscore")
	if score:
		return frappe.utils.flt(score)
	for objective in descendants(item, "primaryObjective"):
		measure = child_text(objective, "minNormalizedMeasure", deep=True)
		if measure and (objective.get("satisfiedByMeasure") or "").lower() == "true":
			return frappe.utils.flt(measure) * 100
	return 0


def local_name(name: str) -> str:
	return name.rsplit("}", 1)[-1]


def descendants(element: Element, name: str) -> list[Element]:
	return [e for e in element.iter() if isinstance(e.tag, str) and local_name(e.tag) == name]


def attribute(element: Element, name: str) -> str | None:
	return next((v for k, v in element.attrib.items() if local_name(k).lower() == name), None)


def child_text(element: Element | None, name: str, deep: bool = False) -> str | None:
	if element is None:
		return None
	children = element.iter() if deep else list(element)
	found = next(
		(c for c in children if isinstance(c.tag, str) and local_name(c.tag).lower() == name.lower()), None
	)
	if found is None:
		return None
	return (found.text or "").strip() or None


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
