"""Files people attach: which they may use, and images pasted into text."""

import mimetypes
import re

import frappe
from bs4 import BeautifulSoup, Comment
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Locate
from frappe.utils import get_datetime, sanitize_html, strip_html

from lms.lms.roles import Member


def validate_image(path: str) -> str:
	"""Make the session user's own uploaded image public; leave any other file private."""
	if not path or "/private" not in path:
		return path

	own_files = frappe.get_all(
		"File",
		filters={"file_url": path, "owner": frappe.session.user},
		fields=["name", "file_url", "file_name"],
	)
	own_file = next(
		(
			row.name
			for row in own_files
			if row.file_url == path
			and (mimetypes.guess_type(row.file_name or path)[0] or "").startswith("image/")
		),
		None,
	)
	if not own_file:
		return path

	# Saved, not set_value: the save is what moves the file to the public folder.
	file = frappe.get_doc("File", own_file)
	same_bytes = {"content_hash": file.content_hash, "is_private": 1, "owner": ("!=", frappe.session.user)}
	if file.content_hash and frappe.db.exists("File", same_bytes):
		# v16 moves the file of every row with these bytes, so another user's keeps its place.
		file = frappe.new_doc("File", file_name=file.file_name, content=file.get_content(encodings=[]))
	file.is_private = 0
	# A learner's file stays private without this: see keep_learner_upload_private.
	file.flags.shown_to_everyone = True
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own upload
	file.save(ignore_permissions=True)
	return file.file_url


def publish_profile_images(doc: Document, method: str | None = None) -> None:
	"""User validate: everyone sees the profile and cover image, so the user's own upload is made public."""
	for fieldname in ("user_image", "cover_image"):
		if not doc.get(fieldname) or not doc.has_value_changed(fieldname):
			continue
		doc.set(fieldname, validate_image(doc.get(fieldname)))
		if doc.get(fieldname).startswith("/private/") and Member().is_learner_only:
			# Saved as it is, only the learner would see it.
			frappe.throw(_("Please use a PNG, JPEG, GIF or WebP image."))


def get_attachable_files(file_urls: list[str], doc: Document, user: str) -> dict[str, "frappe._dict"]:
	"""Each URL in `file_urls` mapped to the File row `user` may attach to `doc`, one query for all of them.

	Eligible: attached to `doc` already, or unattached, owned by `user`, and `user` isn't Guest — that
	owner match already implies read access (file.has_permission), so no per-row query is needed.
	"""
	urls = list(dict.fromkeys(file_urls))
	if not urls:
		return {}

	rows = frappe.get_all(
		"File",
		filters={"file_url": ["in", urls]},
		fields=["name", "file_url", "attached_to_doctype", "attached_to_name", "owner"],
	)

	resolved = {}
	for file_url in urls:
		# tabFile.file_url is case-insensitive, so the "in" filter can return rows for a
		# different URL than the one requested; the exact match here is what decides.
		candidates = [row for row in rows if row.file_url == file_url]

		attached = next(
			(
				row
				for row in candidates
				if row.attached_to_doctype == doc.doctype and row.attached_to_name == doc.name
			),
			None,
		)
		if attached:
			resolved[file_url] = attached
			continue

		candidate = next(
			(
				row
				for row in candidates
				if not row.attached_to_doctype
				and not row.attached_to_name
				and row.owner == user
				and user != "Guest"
			),
			None,
		)
		if candidate:
			resolved[file_url] = candidate

	return resolved


def get_attachable_file(file_url: str, doc: Document, user: str) -> "frappe._dict | None":
	"""The File row at exactly `file_url` that `user` may attach to `doc`."""
	return get_attachable_files([file_url], doc, user).get(file_url)


def validate_attachable_file(doc: Document, fieldname: str) -> None:
	"""Reject a private file URL in `fieldname` that the session user did not upload for `doc`."""
	file_url = doc.get(fieldname)
	if not (file_url or "").startswith("/private/") or not doc.has_value_changed(fieldname):
		return
	if not get_attachable_file(file_url, doc, frappe.session.user):
		frappe.throw(
			_("Please upload the file for {0} again. Only a file you uploaded can be attached.").format(
				_(doc.meta.get_label(fieldname))
			),
			frappe.PermissionError,
		)


def get_upload(file_url: str) -> Document | None:
	"""The earliest File row whose URL is exactly `file_url` (the column ignores case). Frappe adds
	a row for each record that attaches the URL, owned by whoever saved it, so a later row says
	nothing about whose file it is."""
	rows = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_folder": 0},
		fields=["name", "file_url"],
		order_by="creation asc",
	)
	name = next((row.name for row in rows if row.file_url == file_url), None)
	return frappe.get_doc("File", name) if name else None


PRIVATE_FILES = "/private/files/"


def get_private_path(file_url: str) -> str:
	"""`file_url` as the path send_private_file takes, refused unless it is under /private/files/:
	a File may also hold an external URL."""
	if ".." in file_url or not file_url.startswith(PRIVATE_FILES):
		frappe.throw(_("Invalid file path"))
	return file_url.removeprefix("/private")


def get_borrowed_files(doc: Document, fields: tuple[str, ...]) -> list[str]:
	"""Private files of other users that this save newly cites in `fields`. A file uploaded
	since the last save is new too: its URL was cited before it held anything."""
	before = doc.get_doc_before_save()
	cited = _text_of(doc, fields)
	stored = _text_of(before, fields) if before else ""
	last_saved = get_datetime(before.modified) if before else None
	uploads = {}
	for row in _private_files_in(cited):
		if row.file_url in cited:
			# The earliest row is the upload.
			uploads.setdefault(row.file_url, row)
	return [
		url
		for url, upload in uploads.items()
		if upload.owner != frappe.session.user and (url not in stored or upload.creation > last_saved)
	]


def _text_of(doc: Document, fields: tuple[str, ...]) -> str:
	"""As written, and as Frappe stores it: it cleans the text after validate."""
	written = [doc.get(field) or "" for field in fields]
	return "\n".join(written + [sanitize_html(text, always_sanitize=True) for text in written])


def _private_files_in(text: str) -> list[dict]:
	# Each citation with enough after it for its URL, as the text can be long.
	starts = [match.start() for match in re.finditer(PRIVATE_FILES, text)]
	if not starts:
		return []
	citations = "\n".join(text[start : start + 300] for start in starts)
	file = frappe.qb.DocType("File")
	query = (
		frappe.qb.from_(file)
		.select(file.file_url, file.owner, file.creation)
		.where((file.is_private == 1) & file.file_url.like(f"{PRIVATE_FILES}%"))
		.where(Locate(file.file_url, citations) > 0)
		.orderby(file.creation, file.name)
	)
	return query.run(as_dict=True)


MAX_INLINE_IMAGES = 10


MAX_INLINE_IMAGE_BYTES = 5 * 1024 * 1024


def has_message(html: str | None) -> bool:
	"""An image on its own is a message.

	The editor uploads a pasted screenshot as a file and leaves the body around
	it empty, so strip_html returns "" for the one thing a contact-us mail most
	often carries.
	"""
	if not html:
		return False

	if strip_html(html).replace("\xa0", " ").replace("&nbsp;", " ").strip():
		return True

	return bool(BeautifulSoup(html, "html.parser").find(["img", "video"]))


def prepare_inline_images(html: str | None) -> tuple[str, list[dict]]:
	"""Rewrite site images to `embed` and return their bytes alongside.

	frappe turns `<img embed="...">` into a real inline attachment carrying a
	Content-Id (email_body.replace_filename_with_cid), which is the only way a
	private file reaches an external recipient: a /private/files/ URL in an
	email is served to nobody.

	The bytes travel with the message instead of being re-read from a path at
	send time. set_part_html prefers what the caller supplies, and letting
	frappe resolve the path itself means trusting a string the client sent:
	get_filecontent_from_path has no permission check of its own, and matching
	that string against the database first does not help, because
	tabFile.file_url is utf8mb4_unicode_ci while the filesystem is
	case-sensitive. So `/private/files/Offer.pdf`, which the sender uploaded,
	matches the row for `/private/files/offer.pdf`, which they cannot read.
	Here the row decides: its own file_url goes into `embed`, and its own
	content is what travels.
	"""
	if not html:
		return "", []

	soup = BeautifulSoup(html, "html.parser")
	# to_markdown turns a comment into visible text in the plaintext part.
	for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
		comment.extract()

	candidate_tags = []
	for tag in soup.find_all(["img", "video"]):
		src = tag.get("src")
		if isinstance(src, str) and src.startswith(("/files/", "/private/files/")):
			candidate_tags.append((tag, src))

	# One query (plus one permission check per candidate row) for every image in
	# the message, instead of one query per tag: a message with several embeds
	# was otherwise a query per embed.
	files_by_url = get_readable_files([src for _tag, src in candidate_tags])

	inline_images = []
	total_bytes = 0

	for tag, src in candidate_tags:
		file = files_by_url.get(src)
		if not file:
			continue

		if len(inline_images) >= MAX_INLINE_IMAGES:
			frappe.throw(
				_("An email can carry at most {0} images. Please send the rest separately.").format(
					MAX_INLINE_IMAGES
				)
			)

		# Checked against the File row's own recorded size before reading the
		# content, so a file that alone blows the budget is rejected without
		# loading it into memory first.
		if file.file_size and total_bytes + file.file_size > MAX_INLINE_IMAGE_BYTES:
			frappe.throw(
				_("These images come to more than {0} MB. Please send smaller ones.").format(
					MAX_INLINE_IMAGE_BYTES // (1024 * 1024)
				)
			)

		content = read_file_bytes(file)
		total_bytes += len(content)
		if total_bytes > MAX_INLINE_IMAGE_BYTES:
			frappe.throw(
				_("These images come to more than {0} MB. Please send smaller ones.").format(
					MAX_INLINE_IMAGE_BYTES // (1024 * 1024)
				)
			)

		tag["embed"] = file.file_url
		del tag["src"]
		inline_images.append({"filename": file.file_url, "filecontent": content})

	return str(soup), inline_images


def read_file_bytes(file: Document) -> bytes:
	"""The file's bytes as stored. File.get_content on version-16 returns most images and
	PDFs as str, because it tries windows-1250 on any content that is not UTF-8."""
	file.validate_file_path()
	# nosemgrep: frappe-security-file-traversal - validate_file_path keeps the path inside the site's files folders
	with open(file.get_full_path(), "rb") as f:
		return f.read()


def get_readable_files(file_urls: list[str]) -> dict:
	"""The File each URL in `file_urls` resolves to, keyed by that exact URL.

	One query covers every URL. tabFile.file_url is case-insensitive, so a
	caller's string can match more than one row; permission decides between
	them, not which one the database happens to return first.
	"""
	if not file_urls:
		return {}

	candidates = frappe.get_all("File", filters={"file_url": ["in", file_urls]}, fields=["name", "file_url"])
	names_by_lower_url = {}
	for row in candidates:
		names_by_lower_url.setdefault(row.file_url.lower(), []).append(row.name)

	resolved = {}
	for file_url in file_urls:
		if file_url in resolved:
			continue
		for name in names_by_lower_url.get(file_url.lower(), []):
			# has_permission(doc=name) would refetch the row internally to
			# evaluate it; fetch once and pass the doc so a match costs one
			# read, not two.
			candidate = frappe.get_doc("File", name)
			if frappe.has_permission("File", ptype="read", doc=candidate):
				resolved[file_url] = candidate
				break

	return resolved


def attach_file_to_doc(file_url: str, doctype: str, docname: str) -> None:
	"""Point a File row at `docname` so the stored copy renders.

	File.has_permission grants a private file to its owner, an explicit share,
	or whoever can read the document it is attached to. An editor upload is
	attached to nothing, so without this the image in a saved Communication is
	broken for every reader but the sender. Mirrors Helpdesk's
	HDTicket.attach_file_with_doc.
	"""
	# Lock the row this file is attaching to before the check below, or two
	# concurrent callers can both see "no File row yet" and both insert one.
	# Same shape as the batch and course locks elsewhere in this file.
	frappe.db.get_value(doctype, docname, "name", for_update=True)

	filters = {
		"file_url": file_url,
		"attached_to_doctype": doctype,
		"attached_to_name": docname,
	}
	if frappe.db.exists("File", filters):
		return

	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_url": file_url,
			"is_private": 1 if file_url.startswith("/private/") else 0,
			**filters,
		}
	)
	# Without it version-16 re-reads the image as text and writes a copy under a new url.
	file.flags.copy_from_existing_file = True
	# A student cannot create a File row against a Communication they do not own.
	# nosemgrep: lms-unjustified-ignore-permissions - prepare_inline_images already checked has_permission on this file
	file.insert(ignore_permissions=True)
