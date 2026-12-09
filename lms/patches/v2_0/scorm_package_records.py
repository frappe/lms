# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""Give every SCORM chapter an LMS SCORM Package record and move its folder from
private/scorm/<course>/<folder> to private/scorm/<package-id>.

The launch paths stay as stored, so every package plays as it did. Chapters that share
one folder share one record. A folder with no ZIP is repacked into a private File, so
site backups, which skip private/scorm, keep it. Safe to run again: chapters that
already link a package are skipped, and a record whose folder move did not finish
resumes it. A chapter that fails is logged, the rest still migrate, and the
patch then raises, naming the failed chapters."""

import hashlib
import os
import shutil
import tarfile
import unicodedata
import zipfile

import frappe
from frappe import _
from frappe.utils import get_files_path

from lms.lms.scorm import package, storage

BACKUP_NAME = "lms-scorm-legacy-backup.tar.gz"
LEGACY_TREES = (
	("private", "scorm"),
	("private", "scorm_superseded"),
	("public", "scorm"),
	("public", "files", "scorm"),
)
CHAPTER_FIELDS = ["name", "course", "scorm_package", "scorm_package_path", "manifest_file", "launch_file"]


def execute():
	chapters = frappe.get_all(
		"Course Chapter",
		filters={"is_scorm_package": 1, "scorm": ("is", "not set")},
		fields=CHAPTER_FIELDS,
		order_by="name asc",
	)
	if not chapters:
		return
	try:
		backup()
	except Exception:
		frappe.log_error("SCORM migration: backup failed")
	failed = []
	for chapter in chapters:
		try:
			migrate(chapter)
			frappe.db.commit()  # nosemgrep - one chapter at a time, so a crash keeps the ones done
		except Exception:
			frappe.db.rollback()
			frappe.log_error(f"SCORM migration: chapter {chapter.name} failed")
			failed.append(chapter.name)
	prune()
	if failed:
		frappe.throw(
			_(
				"These SCORM chapters did not migrate: {0}. See the Error Log, fix them, then migrate again."
			).format(", ".join(failed))
		)


def log(message: str) -> None:
	frappe.logger("lms").info(f"scorm_package_records: {message}")
	print(message)


def backup() -> None:
	"""Tar the old SCORM folders once, before anything moves: site backups skip them."""
	target = frappe.get_site_path("private", "files", BACKUP_NAME)
	sources = [frappe.get_site_path(*tree) for tree in LEGACY_TREES]
	sources = [source for source in sources if os.path.isdir(source)]
	if os.path.exists(target) or not sources:
		return
	size = sum(get_tree_size(source) for source in sources)
	if shutil.disk_usage(os.path.dirname(target)).free < 2 * size:
		log(f"not enough free disk to back up {size} bytes of SCORM folders; skipped the backup")
		return
	partial = f"{target}.partial"
	with tarfile.open(partial, "w:gz") as tar:
		for source in sources:
			tar.add(source, arcname=os.path.relpath(source, frappe.get_site_path()))
	os.rename(partial, target)
	log(f"backed up the SCORM folders to {target}")


def get_tree_size(root: str) -> int:
	return sum(
		os.path.getsize(os.path.join(folder, name))
		for folder, _dirs, files in os.walk(root)
		for name in files
		if not os.path.islink(os.path.join(folder, name))
	)


def migrate(chapter: frappe._dict) -> None:
	legacy_path = get_legacy_path(chapter.scorm_package_path, chapter.course)
	if chapter.scorm_package_path and not legacy_path:
		frappe.log_error(
			f"SCORM migration: chapter {chapter.name} needs its package uploaded again",
			f"Its stored path {chapter.scorm_package_path} is not a folder of its course {chapter.course},"
			" so its files were not moved.",
		)
	record = find_record(legacy_path)
	if not record:
		record = create_record(chapter, legacy_path)
		# Committed before the folder moves, so a crash leaves a record that names it.
		frappe.db.commit()  # nosemgrep - see above
	if record.status == "Processing":
		settle(record)
	frappe.db.set_value("Course Chapter", chapter.name, "scorm", record.name, update_modified=False)


def normalise(url: str | None) -> str | None:
	"""The stored URL under /scorm/, without empty or "." segments."""
	if not url:
		return None
	path, mark, rest = url.partition("?")
	if path.startswith("/files/scorm/"):
		path = "/scorm/" + path.removeprefix("/files/scorm/")
	return "/" + "/".join(part for part in path.split("/") if part not in ("", ".")) + mark + rest


def get_legacy_path(stored: str | None, course: str) -> str | None:
	"""/scorm/<course>/<folder> for a chapter's own course, else None."""
	path = normalise(stored)
	parts = path.split("/")[1:] if path and "?" not in path else []
	if len(parts) != 3 or parts[0] != "scorm" or parts[1] != course or parts[2] == "..":
		return None
	return path


def find_record(legacy_path: str | None) -> frappe._dict | None:
	"""The record another chapter's migration made for the same folder."""
	if not legacy_path:
		return None
	rows = frappe.get_all(
		"LMS SCORM Package",
		{"legacy_path": legacy_path},
		["name", "status", "legacy_path", "package_file", "launch_path"],
	)
	return next((row for row in rows if row.legacy_path == legacy_path), None)


def create_record(chapter: frappe._dict, legacy_path: str | None) -> frappe._dict:
	prefix = f"{legacy_path}/" if legacy_path else None
	doc = frappe.get_doc(
		{
			"doctype": "LMS SCORM Package",
			"course": chapter.course,
			"package_file": chapter.scorm_package
			if chapter.scorm_package and frappe.db.exists("File", chapter.scorm_package)
			else None,
			"status": "Processing",
			"legacy_path": legacy_path,
			"manifest_path": strip_prefix(chapter.manifest_file, prefix),
			"launch_path": strip_prefix(chapter.launch_file, prefix),
		}
	)
	# A chapter left behind by a deleted course still gets its record.
	doc.flags.ignore_links = True
	doc.insert()
	return frappe._dict(doc.as_dict())


def strip_prefix(url: str | None, prefix: str | None) -> str | None:
	"""The stored path relative to the package folder, query string and all."""
	url = normalise(url)
	if not url or not prefix or not url.startswith(prefix):
		return None
	return url.removeprefix(prefix)


def settle(record: frappe._dict) -> None:
	"""Move the old folder in, or rebuild it from the ZIP, or mark the package Missing."""
	target = storage.get_package_dir(record.name)
	source = None if os.path.isdir(target) else find_folder(record.legacy_path)
	if source:
		os.rename(source, target)
	if os.path.isdir(target):
		finish(record)
	elif record.package_file:
		log(f"{record.legacy_path}: folder missing, re-extracting it from {record.package_file}")
		package.enqueue_processing(record.name)
	else:
		log(f"{record.legacy_path}: folder and ZIP both missing; package {record.name} marked Missing")
		frappe.db.set_value("LMS SCORM Package", record.name, "status", "Missing")


def find_folder(legacy_path: str | None) -> str | None:
	"""The old folder: exactly as stored, then its NFC or NFD spelling, then a unique match
	that differs only in case."""
	if not legacy_path:
		return None
	_empty, _scorm, course, folder = legacy_path.split("/")
	course_dir = os.path.join(storage.get_root(), course)
	for name in dict.fromkeys(
		(folder, unicodedata.normalize("NFC", folder), unicodedata.normalize("NFD", folder))
	):
		if is_plain_dir(os.path.join(course_dir, name)):
			return os.path.join(course_dir, name)
	if not is_plain_dir(course_dir):
		return None
	matches = [n for n in os.listdir(course_dir) if n.casefold() == folder.casefold()]
	matches = [n for n in matches if is_plain_dir(os.path.join(course_dir, n))]
	if len(matches) != 1:
		return None
	log(f"{legacy_path}: using the folder {matches[0]}, which differs in case")
	return os.path.join(course_dir, matches[0])


def is_plain_dir(path: str) -> bool:
	return os.path.isdir(path) and not os.path.islink(path)


def finish(record: frappe._dict) -> None:
	"""Record what the moved folder holds, and repack it when it has no ZIP."""
	values = {}
	if not record.launch_path:
		try:
			values = package.read_manifest(storage.get_package_dir(record.name))
		except frappe.ValidationError as e:
			log(f"{record.legacy_path}: {e}")
			frappe.db.set_value("LMS SCORM Package", record.name, {"status": "Failed", "error": str(e)})
			return
	if record.package_file:
		package_file = record.package_file
		sha256 = hash_file(frappe.get_doc("File", package_file).get_full_path())[0]
	else:
		package_file, sha256 = repack(record)
	expanded_bytes, file_count = storage.get_folder_stats(record.name)
	values.update(
		package_file=package_file,
		sha256=sha256,
		expanded_bytes=expanded_bytes,
		file_count=file_count,
		status="Ready",
	)
	frappe.db.set_value("LMS SCORM Package", record.name, values)


def repack(record: frappe._dict) -> tuple[str, str]:
	"""A private File holding the folder, so a restore can rebuild it, and its SHA-256.
	The ZIP goes straight to disk: a package can be gigabytes."""
	root = storage.get_package_dir(record.name)
	file_name = f"scorm-{record.name}.zip"
	path = get_files_path(file_name, is_private=1)
	# A run that stopped before its commit left this; writing it again is safe.
	with zipfile.ZipFile(f"{path}.partial", "w", zipfile.ZIP_DEFLATED) as archive:
		for folder, _dirs, files in os.walk(root):
			for name in sorted(files):
				member = os.path.join(folder, name)
				if not os.path.islink(member):
					archive.write(member, os.path.relpath(member, root))
	os.replace(f"{path}.partial", path)
	sha256, md5 = hash_file(path)
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"file_url": f"/private/files/{file_name}",
			"is_private": 1,
			"file_size": os.path.getsize(path),
			"content_hash": md5,
		}
	)
	# The bytes are in place: insert the row without reading them into memory.
	file.flags.copy_from_existing_file = True
	file.insert()
	log(f"{record.legacy_path}: had no ZIP, repacked it into {file.file_url}")
	return file.name, sha256


def hash_file(path: str) -> tuple[str, str]:
	"""SHA-256 for the package and MD5 for File.content_hash, read in chunks."""
	sha256, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a File's own path, or the ZIP repack named from the package id
	with open(path, "rb") as file:
		while chunk := file.read(storage.CHUNK_BYTES):
			sha256.update(chunk)
			md5.update(chunk)
	return sha256.hexdigest(), md5.hexdigest()


def prune() -> None:
	"""Drop the emptied <course> folders and log the ones no chapter claimed."""
	root = storage.get_root()
	if not os.path.isdir(root):
		return
	for name in sorted(os.listdir(root)):
		path = os.path.join(root, name)
		if storage.ID_PATTERN.fullmatch(name) or name.startswith(".") or not is_plain_dir(path):
			continue
		if os.listdir(path):
			log(f"left unclaimed SCORM folders in {path}")
		else:
			os.rmdir(path)
