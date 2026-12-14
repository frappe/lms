import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import frappe
from frappe.utils import cint, get_url

from lms.lms.lessons.content import get_editorjs_blocks
from lms.lms.md import find_macros

if TYPE_CHECKING:
	from lms.lms.doctype.course_lesson.course_lesson import CourseLesson


TRACKED_VIDEO_SERVICES = frozenset({"youtube", "vimeo", "cloudflareStream", "bunnyStream"})
TRUSTED_SERVICE = "trusted"
# Mirrors BUILTIN_EMBED_PREFIXES in frontend/src/utils/embeds/providers.ts.
BUILTIN_EMBED_PREFIXES = {
	"youtube": (
		"https://www.youtube.com/",
		"https://youtube.com/",
		"https://youtu.be/",
		"https://www.youtube-nocookie.com/",
	),
	"vimeo": ("https://player.vimeo.com/", "https://vimeo.com/"),
	"cloudflareStream": ("https://iframe.videodelivery.net/",),
	"bunnyStream": ("https://player.mediadelivery.net/", "https://iframe.mediadelivery.net/"),
	"codepen": ("https://codepen.io/",),
	"aparat": ("https://www.aparat.com/",),
	"github": ("data:text/html;charset=utf-8,",),
	"slides": ("https://docs.google.com/",),
	"drive": ("https://drive.google.com/",),
	"docsPublic": ("https://docs.google.com/",),
	"sheetsPublic": ("https://docs.google.com/",),
	"slidesPublic": ("https://docs.google.com/",),
	"codesandbox": ("https://codesandbox.io/",),
}
BUILTIN_EMBED_SERVICES = tuple(BUILTIN_EMBED_PREFIXES)
YOUTUBE_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]+")


def pattern_matches(pattern: str, url: str) -> bool:
	"""Match scheme, host and path of a url against a trusted pattern; query and fragment are ignored."""
	if not is_unambiguous_url(url):
		return False
	try:
		pattern_parts = urlsplit(pattern)
		url_parts = urlsplit(url)
		if url_parts.scheme != "https" or url_parts.port is not None or not url_parts.hostname:
			return False
	except ValueError:
		return False
	return host_matches(pattern_parts.hostname, url_parts.hostname) and path_matches(
		pattern_parts.path or "/", url_parts.path or "/"
	)


def is_unambiguous_url(url: str) -> bool:
	"""Reject urls that browsers and urlsplit parse differently (backslashes, userinfo, dot segments)."""
	if not isinstance(url, str) or any(
		char == "\\" or char.isspace() or not char.isprintable() for char in url
	):
		return False
	try:
		parts = urlsplit(url)
	except ValueError:
		return False
	if parts.username is not None or "@" in parts.netloc:
		return False
	return "%2e" not in parts.path.lower() and not {".", ".."} & set(parts.path.split("/"))


def host_matches(pattern_host: str | None, host: str) -> bool:
	if not pattern_host:
		return False
	if pattern_host.startswith("*."):
		suffix = pattern_host[1:]
		return host.endswith(suffix) and len(host) > len(suffix)
	return host == pattern_host


def path_matches(pattern_path: str, path: str) -> bool:
	expression = ".*".join(re.escape(part) for part in pattern_path.split("*"))
	return re.fullmatch(expression, path) is not None


def validate_url_pattern(pattern: str) -> None:
	"""Throw unless the pattern is an https URL with a literal host (optional leading `*.`) and no port."""
	try:
		parts = urlsplit(pattern or "")
		port = parts.port
	except ValueError:
		frappe.throw(frappe._("{0} is not a valid URL pattern").format(pattern))

	has_wildcard = (parts.hostname or "").startswith("*.")
	host = (parts.hostname or "").removeprefix("*.")
	if parts.scheme != "https":
		frappe.throw(frappe._("URL pattern must start with https://"))
	if has_wildcard and "." not in host:
		frappe.throw(frappe._("URL pattern wildcard needs at least two labels after *."))
	if not host or "*" in host or "[" in (parts.netloc or ""):
		frappe.throw(frappe._("URL pattern needs a host; only a leading *. wildcard is allowed"))
	if port is not None:
		frappe.throw(frappe._("URL pattern must not include a port"))
	if parts.query or parts.fragment:
		frappe.throw(frappe._("URL pattern must not include a query or fragment"))
	site_hosts = {frappe.local.site.lower(), (urlsplit(get_url()).hostname or "").lower()}
	if host in site_hosts or any(host_matches(parts.hostname, site_host) for site_host in site_hosts):
		frappe.throw(frappe._("URL pattern must not point to this site"))


def get_embed_config() -> dict:
	settings = frappe.get_cached_doc("LMS Settings")
	return {
		"disabled_services": [row.service for row in settings.get("disabled_embed_services") or []],
		"trusted_patterns": [row.url_pattern for row in settings.get("trusted_embeds") or [] if row.enabled],
	}


def is_embed_enabled(data: dict, config: dict) -> bool:
	service = data.get("service")
	if service in BUILTIN_EMBED_SERVICES:
		is_switched_on = service not in config["disabled_services"]
		return is_switched_on and has_builtin_embed_url(service, data.get("embed"))
	if service == TRUSTED_SERVICE and isinstance(data.get("embed"), str):
		return any(pattern_matches(pattern, data["embed"]) for pattern in config["trusted_patterns"])
	return False


def has_builtin_embed_url(service: str, embed: str) -> bool:
	"""A built-in block's embed must point at its provider; YouTube may store a bare video id."""
	if not isinstance(embed, str):
		return False
	if service == "youtube" and YOUTUBE_VIDEO_ID.fullmatch(embed):
		return True
	return embed.startswith(BUILTIN_EMBED_PREFIXES[service])


def is_tracked_video_block(block: dict, config: dict) -> bool:
	data = block.get("data") or {}
	return (
		block.get("type") == "embed"
		and data.get("service") in TRACKED_VIDEO_SERVICES
		and is_embed_enabled(data, config)
	)


def get_embed_blocks(*contents: str | None) -> list[dict]:
	return [
		block.get("data") or {}
		for content in contents
		for block in get_editorjs_blocks(content)
		if block.get("type") == "embed"
	]


def get_macro_embeds(body: str | None) -> set[tuple[str, str]]:
	"""(service, url) pairs in legacy body macros."""
	embeds = set()
	for name, value in find_macros(body or ""):
		if name == "Embed":
			service, _separator, url = value.partition("|||")
			embeds.add((service.strip(), url.strip()))
		elif name == "YouTubeVideo":
			embeds.add(("youtube", value if "https://" in value else get_youtube_embed_url(value)))
	return embeds


def extract_youtube_id(url: str) -> str:
	"""Mirror of extractYoutubeID in frontend/src/utils/lessonMacros.ts."""
	match = re.search(r"[?&]v=([^&]+)", url)
	if match:
		return match.group(1)
	return re.split(r"[?#]", url.split("/")[-1])[0]


def get_youtube_embed_url(video_id: str) -> str:
	return f"https://www.youtube.com/embed/{video_id}"


def get_block_embeds(*contents: str | None) -> list[tuple]:
	"""(service, embed) pairs of embed blocks; odd values become text so a malformed block is refused, not a crash."""
	return [
		tuple(value if value is None or isinstance(value, str) else str(value) for value in pair)
		for pair in ((data.get("service"), data.get("embed")) for data in get_embed_blocks(*contents))
	]


def get_saved_embeds(doc: "CourseLesson") -> set[tuple]:
	"""(service, embed) pairs this lesson already had before this save."""
	previous = doc.get_doc_before_save()
	if not previous:
		return set()
	embeds = set(get_block_embeds(previous.content, previous.instructor_content))
	# No legacy macro was ever trusted, so the body cannot vouch for a trusted block.
	embeds |= {embed for embed in get_macro_embeds(previous.body) if embed[0] != TRUSTED_SERVICE}
	if previous.youtube:
		embeds.add(("youtube", get_youtube_embed_url(extract_youtube_id(previous.youtube))))
	return embeds


def get_rejected_embeds(doc: "CourseLesson") -> list[str]:
	"""Embed blocks and body macros that are switched off or untrusted and were not already saved on this lesson."""
	config = get_embed_config()
	saved_embeds = get_saved_embeds(doc)
	embeds = get_block_embeds(doc.content, doc.instructor_content) + list(get_macro_embeds(doc.body))
	return [
		embed or str(service)
		for service, embed in embeds
		if (service, embed) not in saved_embeds
		and not is_embed_enabled({"service": service, "embed": embed}, config)
	]


def get_embed_usage_counts(trusted_patterns: list[str]) -> tuple[dict[str, int], dict[str, int]]:
	"""Lessons using each built-in service and each trusted pattern; a lesson counts once per key."""
	builtin = dict.fromkeys(BUILTIN_EMBED_SERVICES, 0)
	trusted = dict.fromkeys(trusted_patterns, 0)
	lessons = frappe.get_all(
		"Course Lesson",
		fields=["content", "instructor_content"],
		or_filters={"content": ["like", '%"embed"%'], "instructor_content": ["like", '%"embed"%']},
	)
	for lesson in lessons:
		blocks = get_embed_blocks(lesson.content, lesson.instructor_content)
		for service in {data.get("service") for data in blocks} & set(builtin):
			builtin[service] += 1
		urls = [data.get("embed") for data in blocks if data.get("service") == TRUSTED_SERVICE]
		for pattern in trusted:
			if any(isinstance(url, str) and pattern_matches(pattern, url) for url in urls):
				trusted[pattern] += 1
	return builtin, trusted


@frappe.whitelist(methods=["GET"])
def get_embed_settings() -> dict:
	"""Which embed services are off and which sites are trusted, for Moderators."""
	frappe.only_for(["System Manager", "Moderator"])
	settings = frappe.get_doc("LMS Settings")
	rows = settings.get("trusted_embeds") or []
	disabled = {row.service for row in settings.get("disabled_embed_services") or []}
	builtin_counts, trusted_counts = get_embed_usage_counts([row.url_pattern for row in rows])
	return {
		"builtin": [
			{"key": key, "enabled": key not in disabled, "lessons": builtin_counts[key]}
			for key in BUILTIN_EMBED_SERVICES
		],
		"trusted": [
			{
				"name": row.name,
				"title": row.title,
				"url_pattern": row.url_pattern,
				"enabled": bool(row.enabled),
				"lessons": trusted_counts[row.url_pattern],
			}
			for row in rows
		],
	}


@frappe.whitelist(methods=["POST"])
def save_embed_settings(disabled_services: list[str], trusted_embeds: list[dict]) -> dict:
	"""Set which embed services are off and which sites are trusted, for Moderators."""
	frappe.only_for(["System Manager", "Moderator"])
	settings = frappe.get_doc("LMS Settings")
	settings.disabled_embed_services = []
	for service in frappe.parse_json(disabled_services):
		settings.append("disabled_embed_services", {"service": service})
	settings.trusted_embeds = []
	for row in frappe.parse_json(trusted_embeds):
		if not isinstance(row, dict):
			frappe.throw(frappe._("Each trusted embed must be an object"))
		settings.append(
			"trusted_embeds",
			{
				"title": row.get("title"),
				"url_pattern": row.get("url_pattern"),
				"enabled": cint(row.get("enabled")),
			},
		)
	settings.save()
	return get_embed_settings()
