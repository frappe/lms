"""The images and files inside an imported course ZIP."""

import os
import re
import zipfile
from collections.abc import Iterator

import frappe
from frappe import _
from frappe.utils import escape_html

from lms.lms.course_transfer.archive import (
	ALLOWED_ASSET_EXTENSIONS,
	ASSET_MEMBER_ROOTS,
	MAX_IMPORTED_ASSET_BYTES,
	asset_member_path,
	base_name,
	is_safe_zip_member,
	read_json_from_zip,
	read_zip_member,
)
from lms.lms.lessons.content import get_editorjs_blocks


def asset_file_url(asset_name: str, is_private: int) -> str:
	"""Where frappe will serve this asset, which is the URL the content cites."""
	# frappe applies the same rewrite in save_file_on_filesystem. Not imported from
	# there, because get_safe_file_name only exists on develop and this backports.
	safe_name = re.sub(r"[/\\%?#]", "_", asset_name)
	return ("/private/files/" if is_private else "/files/") + safe_name


def existing_asset_urls(file_urls: set[str]) -> set:
	"""Which of these URLs the site already serves, in one locking query.

	Locking because the answer decides whether to insert, and under REPEATABLE READ
	a plain read cannot see a row a concurrent import has already committed.
	`file_url` is indexed; `file_name` is not, and would lock every row scanned.
	Query builder rather than get_all, which would scope File by the caller's own
	read permission and report a taken URL as free.
	"""
	if not file_urls:
		return set()

	File = frappe.qb.DocType("File")
	query = (
		frappe.qb.from_(File).select(File.file_url).where(File.file_url.isin(list(file_urls))).for_update()
	)
	return set(query.run(pluck=True))


def create_asset_doc(asset_name: str, content: bytes, is_private: int, existing: set) -> None:
	"""Create the File the content cites, unless the site already serves that URL."""
	file_url = asset_file_url(asset_name, is_private)
	if file_url in existing:
		return
	asset_doc = frappe.new_doc("File")
	asset_doc.file_name = asset_name
	asset_doc.content = content
	# Explicit: File.set_is_private infers only from file_url, which this row has
	# not got yet, so an unset flag silently means public.
	asset_doc.is_private = is_private
	asset_doc.insert()


def get_referenced_asset_urls(zip_file: zipfile.ZipFile) -> Iterator[str | None]:
	"""Every asset URL the archive's own JSON points at."""
	yield (read_json_from_zip(zip_file, "course.json") or {}).get("image")
	for instructor in read_json_from_zip(zip_file, "instructors.json") or []:
		yield instructor.get("user_image")
	for member in zip_file.namelist():
		if not member.startswith("lessons/") or not member.endswith(".json"):
			continue
		lesson = read_json_from_zip(zip_file, member) or {}
		for block in get_editorjs_blocks(lesson.get("content")):
			if block.get("type") == "upload":
				yield block.get("data", {}).get("file_url")


def get_asset_citations(zip_file: zipfile.ZipFile) -> tuple:
	"""What the content says about its assets, in one pass over the archive's JSON:
	file name -> is_private, and the exact assets/<root>/<name> paths the citations
	expect. The names are the fallback for a flat, pre-ASSET_MEMBER_ROOTS archive and
	the tiebreaker when a name's own root is unconfirmed; anything uncited is private.
	"""
	privacy, member_paths = {}, set()
	for url in get_referenced_asset_urls(zip_file):
		if not isinstance(url, str) or not url:
			continue
		# Private wins a name collision. Such an archive cannot say which of the two
		# same-named files its one entry holds, so it must not be published.
		name = base_name(url)
		privacy[name] = privacy.get(name, 0) or int(url.startswith("/private/"))
		member_paths.add(asset_member_path(url))
	return privacy, member_paths


def member_asset_privacy(member: str) -> int | None:
	"""The privacy the archive path records, or None when the path records none."""
	for root, is_private in ASSET_MEMBER_ROOTS.items():
		if member.startswith(root):
			return is_private
	return None


def asset_is_private(privacy: dict[str, int], member: str, referenced_paths: set[str]) -> int:
	"""Trusts the archive path only when a citation expects the asset there;
	otherwise the citing URL wins, private by default -- except a private root,
	which a same-named public citation can never publish."""
	recorded = member_asset_privacy(member)
	if recorded is not None and member in referenced_paths:
		return recorded
	if recorded == 1:
		return 1
	return privacy.get(base_name(member), 1)


def process_asset_file(zip_file: zipfile.ZipFile, file: str, is_private: int, existing: set) -> None:
	if not is_safe_zip_member(file):
		return
	asset_name = base_name(file)
	content = read_zip_member(zip_file, file, MAX_IMPORTED_ASSET_BYTES)
	create_asset_doc(asset_name, content, is_private, existing)


def validate_assets(members: list[zipfile.ZipInfo]) -> None:
	"""Bound what an uploaded archive may write, and to what.

	Central-directory sizes only, so a compressible archive is turned away unread.
	"""
	for info in members:
		if os.path.splitext(info.filename)[1].lower() not in ALLOWED_ASSET_EXTENSIONS:
			frappe.throw(
				_("Course asset {0} is not a supported image, video, audio or PDF file.").format(
					escape_html(base_name(info.filename))
				)
			)

	if sum(info.file_size for info in members) > MAX_IMPORTED_ASSET_BYTES:
		frappe.throw(
			_("The course's assets exceed the maximum import size of {0} MB").format(
				MAX_IMPORTED_ASSET_BYTES // 1048576
			)
		)


def asset_member_priority(member: str, referenced_paths: set[str]) -> int:
	"""Lower wins a destination URL collision: a member a citation confirms at its
	own path, then any rooted member, then a flat/legacy one -- never whichever
	the zip happened to list first."""
	if member in referenced_paths:
		return 0
	if member_asset_privacy(member) is not None:
		return 1
	return 2


def asset_members(
	zip_file: zipfile.ZipFile, privacy: dict[str, int], referenced_paths: set[str]
) -> list[tuple[zipfile.ZipInfo, int]]:
	"""(member, is_private) pairs to create, one per destination URL. Two members
	can resolve to the same URL (assets/x.png, assets/files/x.png); the
	higher-priority one wins it, not whichever the archive lists first."""
	best = {}
	for info in zip_file.infolist():
		if not info.filename.startswith("assets/") or info.is_dir():
			continue
		if not is_safe_zip_member(info.filename):
			continue
		is_private = asset_is_private(privacy, info.filename, referenced_paths)
		url = asset_file_url(base_name(info.filename), is_private)
		priority = asset_member_priority(info.filename, referenced_paths)
		current = best.get(url)
		if current is None or priority < current[0]:
			best[url] = (priority, info, is_private)
	return [(info, is_private) for _, info, is_private in best.values()]


def create_assets(zip_file: zipfile.ZipFile) -> None:
	privacy, referenced_paths = get_asset_citations(zip_file)
	members = asset_members(zip_file, privacy, referenced_paths)
	validate_assets([info for info, _ in members])
	existing = existing_asset_urls(
		{asset_file_url(base_name(info.filename), is_private) for info, is_private in members}
	)
	for info, is_private in members:
		try:
			process_asset_file(zip_file, info.filename, is_private, existing)
		except Exception:
			# One bad asset must not abort the import. The title stays constant because
			# the member name is attacker-supplied and Error Log stores it in a Data
			# field. No with_context, because the locals hold the asset bytes.
			frappe.log_error(
				title="Course import: asset skipped",
				message=f"{info.filename}\n\n{frappe.get_traceback()}",
			)
