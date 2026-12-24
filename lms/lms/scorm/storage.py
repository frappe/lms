"""SCORM packages on disk: one folder per package id under private/scorm, written only by
a checked extraction and rebuilt from the package's ZIP whenever it goes missing."""

import functools
import hashlib
import io
import os
import re
import shutil
import stat
import tempfile
import time
import unicodedata
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.model.document import Document
from frappe.utils import escape_html

ID_PATTERN = re.compile(r"[0-9a-f]{20}")
STAGING = ".staging"

# Archive bounds. The upload limit only caps the compressed file, and deflate reaches ~1000:1.
MAX_MEMBERS = 10_000
MAX_RATIO = 100
# Small members cannot do harm however well they compress, so the ratio applies above this.
MIN_RATIO_CHECK_BYTES = 1024 * 1024
EXPANSION_FACTOR = 4
MIN_EXPANDED_BYTES = 1024 * 1024 * 1024
MAX_SECONDS = 600
CHUNK_BYTES = 1024 * 1024

DRIVE_LETTER = re.compile(r"[A-Za-z]:")
UTF8_FLAG = 0x800


def get_max_expanded_bytes() -> int:
	"""Four times the site's max file size, and never under 1 GB."""
	return max(MIN_EXPANDED_BYTES, EXPANSION_FACTOR * get_max_file_size())


def get_root() -> str:
	private = frappe.local.conf.get("private_path") or "private"
	return os.path.realpath(frappe.get_site_path(private, "scorm"))


def new_package_id() -> str:
	"""Random, never derived from a title or file name, and never a folder that already exists."""
	while True:
		package_id = frappe.generate_hash(length=20)
		if not os.path.lexists(os.path.join(get_root(), package_id)):
			return package_id


def get_package_dir(package_id: str) -> str:
	"""The package's folder. The id is checked before it touches a path."""
	if not isinstance(package_id, str) or not ID_PATTERN.fullmatch(package_id):
		frappe.throw(_("Invalid SCORM package."), frappe.PermissionError)
	return os.path.join(get_root(), package_id)


def is_extracted(package_id: str) -> bool:
	return os.path.isdir(get_package_dir(package_id))


@contextmanager
def local_copy(file_name: str) -> Iterator[str]:
	"""A disk path to the File's bytes, never read whole: a package can be gigabytes. A File
	stored off this disk is first copied to a temp file in chunks."""
	file = frappe.get_doc("File", file_name)
	file.validate_file_path()
	if path := get_disk_path(file):
		yield path
		return
	with tempfile.NamedTemporaryFile(suffix=".zip") as copy:
		with open_stored_bytes(file) as source:
			shutil.copyfileobj(source, copy, CHUNK_BYTES)
		copy.flush()
		yield copy.name


def get_disk_path(file: Document) -> str | None:
	"""None for a URL, or a frappe.storage driver with no local path."""
	if file.is_remote_file:
		return None
	try:
		return file.get_full_path()
	except frappe.ValidationError:
		return None


def open_stored_bytes(file: Document) -> io.BufferedIOBase:
	# shortcut: Frappe without File._open_stored_bytes (before frappe.storage) has no stream for
	# a remote File, so it is read whole; drop when the oldest supported Frappe has it.
	if hasattr(file, "_open_stored_bytes"):
		return file._open_stored_bytes()
	content = file.get_content()
	return io.BytesIO(content.encode() if isinstance(content, str) else content)


def hash_file(path: str, algorithms: tuple[str, ...] = ("sha256",)) -> tuple[str, ...]:
	"""The hex digests of `algorithms`, read in chunks: SHA-256 for the package, plus MD5
	for File.content_hash when a File is made."""
	hashes = [hashlib.new(name, usedforsecurity=False) for name in algorithms]
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a File's own path, a temp copy of it, or the ZIP the patch repacked
	with open(path, "rb") as file:
		while chunk := file.read(CHUNK_BYTES):
			for digest in hashes:
				digest.update(chunk)
	return tuple(digest.hexdigest() for digest in hashes)


def open_archive(path: str) -> zipfile.ZipFile:
	try:
		return zipfile.ZipFile(path)
	except zipfile.BadZipFile:
		frappe.throw(_("This file is not a valid ZIP archive."))


def check_archive(archive: zipfile.ZipFile) -> list[tuple[str, zipfile.ZipInfo]]:
	"""The members to write, under their checked names. Refuses the archive before a byte is written."""
	infos = archive.infolist()
	if len(infos) > MAX_MEMBERS:
		frappe.throw(_("The archive has more than {0} files").format(MAX_MEMBERS))
	max_bytes = get_max_expanded_bytes()
	if sum(info.file_size for info in infos) > max_bytes:
		frappe.throw(_("The archive expands to more than {0} MB").format(max_bytes // 1048576))

	members = {}
	for info in infos:
		name = get_member_name(info)
		if name is None:
			continue
		check_member(info, name)
		if name in members:
			frappe.throw(_("The archive has {0} twice").format(escape_html(name)))
		members[name] = info
	return list(members.items())


def get_member_name(info: zipfile.ZipInfo) -> str | None:
	"""The member's path as NFC UTF-8 with "/" separators, or None for macOS metadata.
	Anything that could leave the folder is refused."""
	name = info.filename
	if not info.flag_bits & UTF8_FLAG:
		# zipfile decoded it as cp437; most tools without the flag wrote UTF-8 anyway.
		try:
			name = name.encode("cp437").decode("utf-8")
		except UnicodeError:
			pass
	# Windows tools write "\\" between folders; the checks below then apply to the real path.
	name = unicodedata.normalize("NFC", name).replace("\\", "/")
	parts = name.removesuffix("/").split("/")
	if (
		"\0" in name
		or name.startswith("/")
		or DRIVE_LETTER.match(name)
		or any(part in ("", ".", "..") for part in parts)
	):
		frappe.throw(_("Invalid file path in package: {0}").format(escape_html(info.filename)))
	if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
		return None
	return "/".join(parts)


def check_member(info: zipfile.ZipInfo, name: str) -> None:
	"""Only plain files and folders, and none compressed past the ratio."""
	mode = info.external_attr >> 16
	if stat.S_IFMT(mode) and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
		frappe.throw(_("The package has a link or special file: {0}").format(escape_html(name)))
	if info.file_size > max(MIN_RATIO_CHECK_BYTES, MAX_RATIO * info.compress_size):
		frappe.throw(
			_("{0} in the archive is compressed too heavily to extract safely").format(escape_html(name))
		)


def extract(archive: zipfile.ZipFile, package_id: str) -> str:
	"""Write the checked members into a new staging folder and return it. Nothing is
	written under the package's own folder until `commit`."""
	members = check_archive(archive)
	get_package_dir(package_id)
	staging = os.path.join(get_root(), STAGING, f"{package_id}-{frappe.generate_hash(length=8)}")
	os.makedirs(staging, mode=0o755)
	deadline = time.monotonic() + MAX_SECONDS
	budget = get_max_expanded_bytes()
	try:
		for name, info in members:
			budget -= write_member(archive, info, os.path.join(staging, name), budget, deadline)
	except BaseException:
		shutil.rmtree(staging, ignore_errors=True)
		raise
	return staging


def write_member(
	archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: str, budget: int, deadline: float
) -> int:
	"""Copy one member, counting the bytes really read, not what its header claims."""
	if info.is_dir():
		os.makedirs(target, mode=0o755, exist_ok=True)
		return 0
	os.makedirs(os.path.dirname(target), mode=0o755, exist_ok=True)
	written = 0
	# "x" refuses to write through anything already at the path.
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - target is a checked member name under a fresh staging folder
	with archive.open(info) as source, open(target, "xb") as out:
		while chunk := source.read(CHUNK_BYTES):
			written += len(chunk)
			if written > budget:
				frappe.throw(_("The archive expands to more than {0} MB").format(budget // 1048576))
			if time.monotonic() > deadline:
				frappe.throw(_("The package took too long to extract"))
			out.write(chunk)
	return written


def commit(staging: str, package_id: str) -> None:
	os.rename(staging, get_package_dir(package_id))


def discard(staging: str) -> None:
	shutil.rmtree(staging, ignore_errors=True)


def get_folder_stats(package_id: str) -> tuple[int, int]:
	"""Bytes and files in the package's folder."""
	size = count = 0
	for root, _dirs, files in os.walk(get_package_dir(package_id)):
		for name in files:
			size += os.path.getsize(os.path.join(root, name))
			count += 1
	return size, count


def remove_after_commit(package_id: str) -> None:
	"""Delete the folder once the transaction that dropped its record commits. A symlinked
	folder is left alone: whatever it points at is not this package's to delete."""
	path = get_package_dir(package_id)
	frappe.db.after_commit.add(functools.partial(remove, path))


def remove(path: str) -> None:
	if os.path.isdir(path) and not os.path.islink(path):
		shutil.rmtree(path)
