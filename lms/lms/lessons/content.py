"""Reading and cleaning EditorJS content, which lessons and courses store as JSON."""

import json
import re
from typing import Any
from urllib.parse import urlsplit

import frappe
from frappe.utils import escape_html, get_url
from frappe.utils.html_utils import sanitize_html

from lms.lms.html_sanitizer import FORM_CONTROL_TAGS


def sanitize_editorjs(raw: str | None) -> str | None:
	"""Sanitise lesson content without treating the JSON envelope as HTML.

	`content` carries `ignore_xss_filter`, so frappe's field-level `sanitize_html`
	no longer runs over it: it read the whole JSON document as markup and left the
	field unparseable. `sanitize_json` is the gate instead, string by string.

	Text that is not EditorJS JSON, even after `load_editorjs` repairs it, is
	HTML-escaped rather than cleaned: escaping is reversible, so the author can
	still recover it by hand. Content that nests too deeply is treated the same.
	"""
	try:
		data, _repaired = load_editorjs(raw)
		return dump_editorjs(drop_unsafe_embeds(sanitize_json(data)))
	except (TypeError, ValueError, RecursionError):
		return escape_markup(raw)


def get_editorjs_blocks(content: str | None) -> list[dict[str, Any]]:
	"""Return the EditorJS block list for `content`, or [] if it isn't EditorJS JSON.

	The lesson content field can legitimately hold non-JSON (e.g. a lesson edited from
	the Desk form, whose raw textarea has no EditorJS editor). Every reader of lesson
	content must go through this so a stray URL/text can't 500 a save, the course
	outline, the assessment list, or progress tracking. Mirrors sanitize_editorjs:
	fail soft instead of raising.
	"""
	try:
		data = json.loads(content)
	except (TypeError, ValueError):
		return []
	if not isinstance(data, dict):
		return []
	blocks = data.get("blocks")
	if not isinstance(blocks, list):
		return []
	# Keep only blocks a reader can safely reach block["data"][...] on: the block must be a
	# dict, and `data` (if present) must be a dict. A present-but-non-dict data (null, str,
	# or a list like {"type": "quiz", "data": "x"}) is dropped; note a plain `.get("data", {})` guard
	# wouldn't save the null case. Hand-authored/partial content must not AttributeError a
	# save, the outline, or progress tracking.
	valid_blocks = []
	for block in blocks:
		if not isinstance(block, dict):
			continue
		if "data" in block and not isinstance(block["data"], dict):
			continue
		valid_blocks.append(block)
	return valid_blocks


# EditorJS nests a handful of levels, and a nested list adds two per level.
# Anything deeper is not lesson content, and walking it could exhaust the stack.
MAX_EDITORJS_DEPTH = 32


def sanitize_json(node: Any, depth: int = 0) -> Any:
	if depth > MAX_EDITORJS_DEPTH:
		raise ValueError("Lesson content nests too deeply")
	if isinstance(node, dict):
		# A key with markup is never an EditorJS key. It is dropped, not cleaned, since
		# a cleaned key could equal a real one and overwrite its value.
		return {k: sanitize_json(v, depth + 1) for k, v in node.items() if sanitize_json(k) == k}
	if isinstance(node, list):
		return [sanitize_json(v, depth + 1) for v in node]
	if isinstance(node, str) and ("<" in node or ">" in node):
		return sanitize_html(node, always_sanitize=True, disallowed_tags=FORM_CONTROL_TAGS)
	return node


# The embed tool writes `data.embed` into an iframe `src` as is.
SAFE_EMBED_URL = re.compile(r"https?://[^\s\\\x00-\x1f\x7f]+", re.IGNORECASE)


YOUTUBE_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]+")


def is_safe_embed(data: dict[str, Any]) -> bool:
	url = data.get("embed")
	if not isinstance(url, str):
		return False
	if data.get("service") == "youtube" and YOUTUBE_VIDEO_ID.fullmatch(url):
		return True
	if not SAFE_EMBED_URL.fullmatch(url):
		return False
	try:
		host = urlsplit(url).hostname
	except ValueError:
		return False
	return bool(host) and host not in {frappe.local.site, urlsplit(get_url()).hostname}


def drop_unsafe_embeds(data: dict[str, Any]) -> dict[str, Any]:
	"""Drop embed blocks whose iframe source is not an external http(s) URL."""
	if not isinstance(data, dict) or not isinstance(data.get("blocks"), list):
		return data
	data["blocks"] = [
		block
		for block in data["blocks"]
		if not (isinstance(block, dict) and block.get("type") == "embed")
		or (isinstance(block.get("data"), dict) and is_safe_embed(block["data"]))
	]
	return data


# Rows written before `content` carried `ignore_xss_filter` were mangled by nh3
# reading the JSON as markup. Same list as SANITISER_ARTEFACTS in
# frontend/src/utils/lessonForm.ts, which undoes them on read.
SANITISER_ARTEFACTS = (
	(re.compile(r'="\\&quot;(.*?)\\&quot;"', re.DOTALL), r'=\\"\1\\"'),
	(re.compile(r' rel="noopener noreferrer"'), r' rel=\\"noopener noreferrer\\"'),
)


def load_editorjs(raw: str | None) -> tuple:
	"""Parse lesson content as `(data, repaired)`, undoing the old sanitiser's
	artefacts if they stop it parsing. Escaping the mangled text instead would
	leave the lesson unreadable, so a title-only save repairs it here."""
	try:
		return json.loads(raw), False
	except (TypeError, ValueError):
		repaired = undo_sanitiser_artefacts(raw)
		if repaired == raw:
			raise
		return json.loads(repaired), True


def dump_editorjs(data: dict[str, Any]) -> str:
	return json.dumps(data, separators=(",", ":"))


# `<` and `>` as JSON may spell them.
JSON_ANGLE_BRACKET = re.compile(r"\\u(003c|003e)", re.IGNORECASE)


def escape_markup(raw: str | None) -> str | None:
	"""Text without `<` or `>` is kept, so text escaped once is not escaped again."""
	if not isinstance(raw, str):
		return raw
	raw = JSON_ANGLE_BRACKET.sub(lambda match: chr(int(match[1], 16)), raw)
	return escape_html(raw) if "<" in raw or ">" in raw else raw


def undo_sanitiser_artefacts(raw: str | None) -> str | None:
	if not isinstance(raw, str):
		return raw
	(quoted, requoted), (rel, escaped_rel) = SANITISER_ARTEFACTS
	# Past the last closing quote, each opening one would read the rest of the text for nothing.
	text, closing, rest = raw.rpartition(r'\&quot;"')
	return rel.sub(escaped_rel, quoted.sub(requoted, text + closing) + rest)
