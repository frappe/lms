"""SCORM packages on disk: extract a chapter's ZIP inside its course directory, and remove it."""

import os
import shutil
import stat
import zipfile
from xml.dom.minidom import parseString

import frappe
from frappe import _

from lms.lms.course_import_export import validate_archive


def _stored_scorm_values(name: str | None, posted_package: str) -> dict | None:
	"""The extraction already on `name`, when `posted_package` cannot be extracted.

	Returns None — meaning "extract normally" — unless all three hold:

	- this is an edit of an existing chapter,
	- the File behind the posted package is gone, so extraction is impossible,
	- and the caller posted the package the chapter already has.

	That last condition is what keeps this to the rename case. Without it, a
	creator replacing a package whose File row happened to be missing would get a
	success response and a chapter still serving the old content.
	"""
	if not name or frappe.db.exists("File", posted_package):
		return None
	stored = frappe.db.get_value(
		"Course Chapter",
		name,
		["scorm_package", "scorm_package_path", "manifest_file", "launch_file"],
		as_dict=True,
	)
	if not stored or not stored.get("scorm_package_path"):
		return None
	if stored.get("scorm_package") != posted_package:
		return None
	return stored


def _scorm_url(abs_path: str) -> str:
	"""Map an extracted SCORM disk path (<site>/private/scorm/...) to the location-independent "/scorm/<course>/<title>/..." URL stored on Course Chapter. Same shape legacy public chapters have, so no DB change."""
	rel = os.path.relpath(abs_path, frappe.get_site_path("private"))
	return "/" + rel.replace(os.sep, "/")


def _scorm_extract_path(course: str, title: str) -> str:
	"""Resolve the SCORM extraction dir, contained to this course's directory (an attacker-controlled chapter title must not traverse out → cross-course overwrite / same-origin stored XSS)."""
	scorm_root = os.path.realpath(frappe.get_site_path("private", "scorm"))
	course_root = os.path.realpath(frappe.get_site_path("private", "scorm", course))

	# The course segment must resolve strictly inside the scorm root, never the root itself (empty/"." course).
	if not course_root.startswith(scorm_root + os.sep):
		frappe.throw(_("Invalid course or chapter name"))

	# A "/" only joins segments; "", "." or ".." as one is a traversal attempt
	# and must be rejected, not sanitised into something that merges two chapters.
	segments = title.split("/")
	if any(segment in ("", ".", "..") for segment in segments):
		frappe.throw(_("Invalid course or chapter name"))

	# Must resolve strictly inside the course dir; belt-and-suspenders against
	# anything the segment check above didn't anticipate.
	extract_path = os.path.realpath(os.path.join(course_root, "-".join(segments)))
	if not extract_path.startswith(course_root + os.sep):
		frappe.throw(_("Invalid course or chapter name"))

	return extract_path


def extract_package(course: str, title: str, scorm_package: dict):
	package = frappe.get_doc("File", scorm_package.name)
	zip_path = package.get_full_path()
	extract_path = _scorm_extract_path(course, title)

	# Extract to a sibling of the real dir and only swap it in once every check
	# passes, so a rejected replacement never touches the chapter's working files.
	tmp_path = f"{extract_path}.tmp-{frappe.generate_hash(length=8)}"
	try:
		with zipfile.ZipFile(zip_path, "r") as zf:
			validate_archive(zf)

			dest = os.path.realpath(tmp_path)
			for info in zf.infolist():
				# Reject symlink entries outright: a symlink + a path through it could escape the course dir once materialised.
				if stat.S_ISLNK(info.external_attr >> 16):
					frappe.throw(_("Invalid file path in package"))
				target = os.path.realpath(os.path.join(tmp_path, info.filename))
				if not target.startswith(dest + os.sep) and target != dest:
					frappe.throw(_("Invalid file path in package"))
			zf.extractall(tmp_path)

		# Resolve the manifest now, while a hostile/malformed one still leaves the
		# chapter's existing package (at extract_path) untouched. A package with no
		# manifest at all is unchanged behaviour: get_launch_file returns None for it.
		get_launch_file(tmp_path)

		if os.path.exists(extract_path):
			shutil.rmtree(extract_path)
		shutil.move(tmp_path, extract_path)
	except Exception:
		if os.path.exists(tmp_path):
			shutil.rmtree(tmp_path)
		raise

	return extract_path


def get_manifest_file(extract_path: str):
	manifest_file = None
	for root, _dirs, files in os.walk(extract_path):
		for file in files:
			if file == "imsmanifest.xml":
				manifest_file = os.path.join(root, file)
				break
		if manifest_file:
			break
	return manifest_file


def get_launch_file(extract_path: str):
	launch_file = None
	manifest_file = get_manifest_file(extract_path)

	if manifest_file:
		# A symlinked manifest could point outside the package.
		if not os.path.realpath(manifest_file).startswith(os.path.realpath(extract_path) + os.sep):
			frappe.throw(_("The SCORM manifest must be inside the package."))
		# nosemgrep: frappe-security-file-traversal - the path is checked to stay inside the package above
		with open(manifest_file) as file:
			data = file.read()
			dom = parseString(data)
			resource = dom.getElementsByTagName("resource")
			for res in resource:
				if (
					res.getAttribute("adlcp:scormtype") == "sco"
					or res.getAttribute("adlcp:scormType") == "sco"
				):
					launch_file = res.getAttribute("href")
					break

		if launch_file:
			launch_file = os.path.join(os.path.dirname(manifest_file), launch_file)

	return launch_file


def delete_scorm_package(chapter: str):
	"""Remove the package this chapter extracted, and nothing else: scorm_package_path is a plain field any course writer can set."""
	course, stored = frappe.db.get_value("Course Chapter", chapter, ["course", "scorm_package_path"])
	if not stored:
		return

	# Packages extracted before 68e7b210e live under public/scorm, everything since under private/scorm.
	dirs = {root: _scorm_package_dir(root, course, stored) for root in ("private", "public")}
	if not any(dirs.values()):
		return

	# Compare resolved directories, not raw strings: "/scorm/C/Shared" and
	# "/scorm/C/./Shared" name the same package but would not string-match.
	sibling_paths = frappe.get_all(
		"Course Chapter", filters={"course": course, "name": ["!=", chapter]}, pluck="scorm_package_path"
	)
	for sibling in sibling_paths:
		if not sibling:
			continue
		sibling_dirs = {root: _scorm_package_dir(root, course, sibling) for root in dirs}
		if any(package_dir and package_dir == sibling_dirs[root] for root, package_dir in dirs.items()):
			return

	# Removed once the delete commits, so a delete refused later in this transaction
	# still finds its package.
	package_dirs = [package_dir for package_dir in dirs.values() if package_dir]
	frappe.db.after_commit.add(lambda: _remove_dirs(package_dirs))


def _remove_dirs(dirs: list[str]):
	for path in dirs:
		if os.path.isdir(path):
			shutil.rmtree(path)


def _scorm_package_dir(root: str, course: str, stored: str) -> str | None:
	"""The directory "/scorm/<course>/<title>" names under <site>/<root>/scorm, or None unless it is exactly one package of `course`."""
	segments = [segment for segment in stored.strip("/").split("/") if segment not in ("", ".")]
	if len(segments) != 3 or segments[0] != "scorm" or segments[1] != course:
		return None

	course_root = os.path.join(os.path.realpath(frappe.get_site_path(root, "scorm")), course)
	package_dir = os.path.realpath(os.path.join(course_root, segments[2]))
	# Checked after symlinks resolve, so neither segment can point the rmtree elsewhere.
	if os.path.dirname(package_dir) != course_root:
		return None
	return package_dir
