"""Course ZIP files: limits, safety checks and what export and import share."""

import hashlib
import json
import os
import re
import zipfile
from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, get_files_path
from frappe.utils.file_manager import is_safe_path

# What a course legitimately embeds. Active-document types (.html, .xhtml, .js, .xsl)
# would be written to /files/ and served inline, which is stored XSS on the LMS origin;
# SVG is excluded for the same reason it is excluded from quiz answers (script-bearing).
ALLOWED_ASSET_EXTENSIONS = {
	".png",
	".jpg",
	".jpeg",
	".gif",
	".webp",
	".avif",
	".bmp",
	".mp4",
	".webm",
	".ogg",
	".mp3",
	".wav",
	".m4a",
	".pdf",
}


MAX_IMPORTED_ASSET_BYTES = 200 * 1024 * 1024


# Archive root -> is_private, mirroring the URL the content cites. A course can embed
# /files/x.png and /private/files/x.png at once: two files on the site, one base name.
ASSET_MEMBER_ROOTS = {"assets/files/": 0, "assets/private/files/": 1}


# Bounds on what an uploaded archive (course import or SCORM package) may expand to.
# The upload cap only limits the compressed file, and deflate reaches ~1000:1.
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024


MAX_ARCHIVE_MEMBERS = 10_000


MAX_COMPRESSION_RATIO = 100


# Small members cannot do harm however well they compress, so the ratio only applies above this.
MIN_RATIO_CHECK_BYTES = 1024 * 1024


MAX_ARCHIVE_JSON_BYTES = 10 * 1024 * 1024


def get_local_file_path(file_doc: Document) -> str | None:
	"""The file's path on disk, only if it is inside the site's files folders and
	file_doc.file_url is its canonical url there (no `//` or `./` aliases)."""
	if not file_doc.file_url.startswith(("/files/", "/private/files/")):
		return None
	try:
		file_path = os.path.realpath(file_doc.get_full_path())
	except frappe.ValidationError:
		frappe.clear_last_message()
		return None

	for url_prefix, is_private in (("/files/", 0), ("/private/files/", 1)):
		root = os.path.realpath(get_files_path(is_private=is_private))
		if os.path.commonpath((root, file_path)) != root or not os.path.isfile(file_path):
			continue
		if url_prefix + os.path.relpath(file_path, root) == file_doc.file_url:
			return file_path
	return None


def asset_member_path(asset: str) -> str:
	"""Where the archive stores an asset, under the root that records its privacy.
	Flattened to one assets/<name>, a same-named public and private file would
	share one entry and the import could only recreate one of the two URLs."""
	root = "assets/private/files/" if asset.startswith("/private/") else "assets/files/"
	return root + sanitize_string(os.path.basename(asset))


def get_file_md5(file_path: str) -> str | None:
	"""The md5 Frappe stores as File.content_hash, read in chunks so a large ZIP is not held in memory."""
	digest = hashlib.md5(usedforsecurity=False)
	# nosemgrep: frappe-security-file-traversal - file_path comes from get_local_file_path, inside the site's files folders
	with open(file_path, "rb") as f:
		for chunk in iter(lambda: f.read(1024 * 1024), b""):
			digest.update(chunk)
	return digest.hexdigest()


def validate_archive(zip_file: zipfile.ZipFile) -> None:
	"""Refuse an archive that would expand past the limits, judged from its central
	directory before any member is read. zipfile stops each read at the declared
	size, so the declared sizes bound what extraction can write."""
	members = zip_file.infolist()
	if len(members) > MAX_ARCHIVE_MEMBERS:
		frappe.throw(_("The archive has more than {0} files").format(MAX_ARCHIVE_MEMBERS))

	if sum(info.file_size for info in members) > MAX_ARCHIVE_BYTES:
		frappe.throw(_("The archive expands to more than {0} MB").format(MAX_ARCHIVE_BYTES // 1048576))

	for info in members:
		if info.file_size > max(MIN_RATIO_CHECK_BYTES, MAX_COMPRESSION_RATIO * info.compress_size):
			frappe.throw(
				_("{0} in the archive is compressed too heavily to extract safely").format(
					escape_html(info.filename)
				)
			)


def read_zip_member(zip_file: zipfile.ZipFile, name: str, limit: int) -> bytes:
	"""A member's bytes, capped by what is actually read rather than by its header."""
	with zip_file.open(name) as f:
		data = f.read(limit + 1)
	if len(data) > limit:
		frappe.throw(_("{0} in the archive is too large to import").format(escape_html(name)))
	return data


def read_json_from_zip(
	zip_file: zipfile.ZipFile, filename: str
) -> dict[str, Any] | list[dict[str, Any]] | None:
	try:
		return json.loads(read_zip_member(zip_file, filename, MAX_ARCHIVE_JSON_BYTES))
	except frappe.ValidationError:
		raise
	except KeyError:
		# No such member: optional ones like instructors.json may be absent.
		return None
	except Exception as e:
		frappe.log_error(f"Error reading {filename} from ZIP: {e}")
		return None


def sanitize_string(
	value: str | None,
	allow_spaces: bool = True,
	max_length: int | None = None,
	replacement_char: str | None = None,
	escape_html_content: bool = True,
	strip_whitespace: bool = True,
) -> str:
	"""
	Unified function to sanitize strings for various use cases.

	Args:
		value: String to sanitize
		allow_spaces: Whether to allow spaces in the output (True for names, False for filenames)
		max_length: Maximum length to truncate to (None for no limit)
		replacement_char: Character to replace invalid chars with (None to remove them)
		escape_html_content: Whether to escape HTML entities
		strip_whitespace: Whether to strip leading/trailing whitespace

	Returns:
		Sanitized string
	"""
	if not value:
		return value

	if strip_whitespace:
		value = value.strip()
	if max_length:
		value = value[:max_length]

	if escape_html_content:
		value = escape_html(value)

	if allow_spaces:
		invalid_pattern = r"[^a-zA-Z0-9\s\-\.]"
		valid_pattern = r"^[a-zA-Z0-9\s\-\.]+$"
	else:
		invalid_pattern = r"[^a-zA-Z0-9_\-\.]"
		valid_pattern = r"^[a-zA-Z0-9_\-\.]+$"

	if replacement_char is None:
		if not re.match(valid_pattern, value):
			value = re.sub(invalid_pattern, "", value)
	else:
		value = re.sub(invalid_pattern, replacement_char, value)

	return value


def get_assessment_map() -> dict[str, str]:
	return {"quiz": "LMS Quiz", "assignment": "LMS Assignment", "program": "LMS Programming Exercise"}


def base_name(path: str) -> str:
	return path.split("/")[-1]


def is_safe_zip_member(name: str) -> bool:
	"""Whether an archive member name is safe to reduce to a file name.

	`is_safe_path` cannot answer this -- it resolves against the process working
	directory, the bench's `sites/`, so every member name it was handed came back
	False and no imported asset was ever created.
	"""
	if not name or name.startswith("/") or "\\" in name:
		return False
	*directories, basename = name.split("/")
	if any(part in ("", ".", "..") for part in directories):
		return False
	return basename not in ("", ".", "..")


def validate_zip_file(zip_file_path: str) -> None:
	if not os.path.exists(zip_file_path) or not zipfile.is_zipfile(zip_file_path):
		frappe.throw(_("Invalid ZIP file"))

	if not is_safe_path(zip_file_path):
		frappe.throw(_("Unsafe file path detected"))
