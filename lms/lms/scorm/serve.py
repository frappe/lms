"""Serving SCORM packages: one token-checked route, /scorm-play/<token>/<package>/<path>, in a
sandbox with an opaque origin, plus redirects from the old /scorm/ and /files/scorm/ URLs."""

import json
import mimetypes
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from urllib.parse import quote, unquote, urlsplit

import frappe
import werkzeug.utils
from frappe.utils.response import x_accel_response
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Response

from lms.lms.scorm import storage, tracking

PLAY_PREFIX = "scorm-play/"
LEGACY_PREFIXES = ("scorm/", "files/scorm/")
PLAY_TOKEN_TTL = 12 * 60 * 60
ACCESS_TTL = 60

# Everything a package may need except allow-same-origin, which would hand it the
# site's cookies, and top navigation, which would let it replace the LMS page.
SANDBOX = (
	"sandbox allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox "
	"allow-modals allow-downloads allow-pointer-lock allow-presentation"
)
SANDBOX_HEADERS = {
	"Content-Security-Policy": SANDBOX,
	# The play URL carries its token, so it must not leak to what a package links to.
	"Referrer-Policy": "no-referrer",
	"X-Content-Type-Options": "nosniff",
	# A sandboxed package has an opaque origin, so its own fetch, XHR and module script
	# reads of its files are cross-origin. The token in the URL is what grants access and
	# no cookie is involved, so any origin may read what the token already opens.
	"Access-Control-Allow-Origin": "*",
}
# Only the LMS page may frame the launch file. Not set on the package's other files: a
# frame the package nests has the package's opaque origin as an ancestor, which no
# frame-ancestors source matches.
LAUNCH_POLICY = f"{SANDBOX}; frame-ancestors 'self'"
# Types that cannot run script, which nginx may stream without the sandbox header.
ACCEL_TYPES = re.compile(r"(video|audio|font)/|image/(?!svg)")

_HEAD = re.compile(rb"<head\b[^>]*>", re.IGNORECASE)
_HTML = re.compile(rb"<html\b[^>]*>", re.IGNORECASE)
_DOCTYPE = re.compile(rb"<!doctype\b[^>]*>", re.IGNORECASE)


def get_play_url(package: frappe._dict, lesson: str) -> str:
	"""The launch file behind a token that lets this learner's sandboxed package load the
	rest of its own files, which it cannot do with the session cookie."""
	return get_play_prefix(package.name, lesson) + quote_path(package.launch_path)


def get_play_prefix(package: str, lesson: str) -> str:
	token = frappe.generate_hash(length=32)
	claims = {"user": frappe.session.user, "package": package, "lesson": lesson}
	frappe.cache.set_value(get_cache_key(token), claims, expires_in_sec=PLAY_TOKEN_TTL)
	return f"/{PLAY_PREFIX}{token}/{package}/"


def quote_path(path: str) -> str:
	"""Percent-encode the path and keep a query string or fragment as the manifest wrote it."""
	split = min((i for i in (path.find("?"), path.find("#")) if i >= 0), default=len(path))
	return quote(path[:split], safe="/") + path[split:]


def read_play_token(token: str) -> frappe._dict | None:
	if not token or not re.fullmatch(r"[0-9a-f]{32}", token):
		return None
	claims = frappe.cache.get_value(get_cache_key(token))
	return frappe._dict(claims) if claims else None


def get_cache_key(token: str) -> str:
	return f"lms:scorm-play:{token}"


def render(path: str) -> Response:
	if path.startswith(PLAY_PREFIX):
		return serve_play_path(path)
	return redirect_legacy_path(path)


def serve_play_path(path: str) -> Response:
	"""A file of the token's package. The token stands in for the session cookie the
	sandboxed package does not send, for one learner, one package and one lesson."""
	token, _, rest = path.removeprefix(PLAY_PREFIX).partition("/")
	package, _, relpath = rest.partition("/")
	claims = read_play_token(token)
	if not claims or claims.package != package:
		raise frappe.PermissionError
	package_dir = storage.get_package_dir(package)
	file_path = find_file(package_dir, relpath)
	# Any path that resolves to the launch file ("", "index", its folder) is the launch.
	launch_path = frappe.db.get_value("LMS SCORM Package", package, "launch_path") or ""
	launch_file = launch_path and find_file(package_dir, unquote(launch_path.split("?")[0].split("#")[0]))
	is_launch = bool(launch_file) and file_path == launch_file
	check_token_access(token, claims, is_launch)
	if not file_path:
		# A cached 404 would outlive the rebuild that brings this file back.
		frappe.local.no_cache = 1
		raise frappe.PageDoesNotExistError
	return file_response(file_path, claims, is_launch)


def check_token_access(token: str, claims: frappe._dict, is_launch: bool) -> None:
	"""The full check on every launch, and at most once a minute for the files a launch
	loads: a package asks for hundreds. Lost access stops them within ACCESS_TTL."""
	key = f"{get_cache_key(token)}:access"
	if not is_launch and frappe.cache.get_value(key):
		return
	try:
		with acting_as(claims.user):
			check_access(claims.package, [claims.lesson])
	except frappe.PermissionError:
		# Lost access stops the package's other files now, not when the cached check expires.
		frappe.cache.delete_value(key)
		raise
	frappe.cache.set_value(key, 1, expires_in_sec=ACCESS_TTL)


def check_access(package: str, lessons: list[str | None]) -> str:
	"""The first of `lessons` whose chapter plays `package` and that the session user may open
	now. Sequential courses gate the bytes too, or the package would route around the gate."""
	from lms.lms.doctype.course_chapter.course_chapter import resolve_scorm_access

	# A replaced package still plays, for a day, in the tabs its chapter had open.
	replaced_by = frappe.db.get_value(
		"LMS SCORM Package", {"name": package, "status": "Superseded"}, "replaced_by"
	)
	plays = {package, replaced_by} - {None}
	for lesson in lessons:
		chapter = lesson and frappe.db.get_value("Course Lesson", lesson, ["chapter", "course"], as_dict=True)
		if not chapter or frappe.db.get_value("Course Chapter", chapter.chapter, "scorm") not in plays:
			continue
		access = resolve_scorm_access(chapter.course, lesson)
		if access.can_access and not access.locked:
			return lesson
	frappe.logger("lms.security").warning(
		"SCORM resource access denied: user=%s package=%s", frappe.session.user, package
	)
	raise frappe.PermissionError


@contextmanager
def acting_as(user: str) -> Iterator[None]:
	"""Run the access checks as the token's learner, then put this request's own
	session back as it was: set_user also overwrites the sid and session data."""
	session = frappe.local.session
	saved = (session.user, session.sid, session.data, frappe.local.form_dict)
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser - the learner a valid play token was issued to, only for the access checks
	frappe.set_user(user)
	try:
		yield
	finally:
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser - restores the request's own user
		frappe.set_user(saved[0])
		session.sid, session.data, frappe.local.form_dict = saved[1:]


def find_file(package_dir: str, relpath: str) -> str | None:
	"""The file `relpath` names inside the package, resolved, so neither `..` nor a symlink
	reaches past the package folder."""
	root = os.path.realpath(package_dir)
	requested = os.path.realpath(os.path.join(root, relpath))
	if os.path.commonpath((root, requested)) != root:
		raise frappe.PermissionError
	candidates = [requested, os.path.join(requested, "index.html")]
	if not os.path.splitext(requested)[1]:
		candidates.insert(1, f"{requested}.html")
	path = next((c for c in candidates if os.path.isfile(c)), None)
	if not path and not os.path.exists(requested):
		path = find_by_name(root, os.path.basename(requested))
	if not path:
		return None
	resolved = os.path.realpath(path)
	if os.path.commonpath((root, resolved)) != root:
		raise frappe.PermissionError
	return resolved


def find_by_name(root: str, name: str) -> str | None:
	"""Packages that reference an asset by a wrong relative path still play: the first
	file of that name anywhere in the package is served."""
	for folder, dirs, files in os.walk(root):
		# Sorted in place: the walk stays lazy and stops at the first match.
		dirs.sort()
		if name in files:
			return os.path.join(folder, name)
	return None


def file_response(path: str, claims: frappe._dict, is_launch: bool) -> Response:
	"""The package is the course author's markup, so it runs with no origin of its own: no
	session, no CSRF token, no reach into the LMS page."""
	mimetype = mimetypes.guess_type(path)[0] or "application/octet-stream"
	if mimetype == "text/html":
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - find_file resolved the path inside the package directory
		with open(path, "rb") as f:
			response = Response(inject_bridge(f.read(), claims.user, claims.lesson, claims.package))
		# The HTML carries this learner's saved values; the rest is the same for everyone.
		response.headers["Cache-Control"] = "private, no-store"
	elif frappe.local.request.headers.get("X-Use-X-Accel-Redirect") and ACCEL_TYPES.match(mimetype):
		private_path = os.path.relpath(path, frappe.get_site_path())
		response = x_accel_response("/protected/" + private_path, os.path.basename(path), mimetype, False)
	else:
		response = werkzeug.utils.send_file(path, frappe.local.request.environ, conditional=True)
		response.headers["Cache-Control"] = "private, max-age=3600"
	response.headers.update(SANDBOX_HEADERS)
	if is_launch:
		response.headers["Content-Security-Policy"] = LAUNCH_POLICY
	response.mimetype = mimetype
	return response


def inject_bridge(html: bytes, user: str, lesson: str | None, package: str | None = None) -> bytes:
	"""Puts the SCORM API in the package's own window, before its scripts run, with the
	learner's saved values; what it sets is posted to the player page."""
	data_from_lms = package and frappe.db.get_value("LMS SCORM Package", package, "data_from_lms")
	values = tracking.get_initial_values(user, lesson, data_from_lms)
	payload = json.dumps({"origin": get_site_origin(), "values": values})
	payload = payload.replace("<", "\\u003c").replace("\u2028", "\\u2028")
	script = f"<script>{get_bridge_source()}({payload});</script>".encode()

	for pattern in (_HEAD, _HTML, _DOCTYPE):
		match = pattern.search(html)
		if match:
			return html[: match.end()] + script + html[match.end() :]
	return script + html


def get_site_origin() -> str:
	"""Where the player page is: the iframe loads from the same address, which a
	configured host_name need not be. The browser drops a message sent elsewhere."""
	url = urlsplit(frappe.utils.get_host_name_from_request() or frappe.utils.get_url())
	return f"{url.scheme}://{url.netloc}"


@cache
def get_bridge_source() -> str:
	"""Read once per process: it is served inside every HTML file of a package."""
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a fixed file shipped with this app, no request input in the path
	with open(frappe.get_app_path("lms", "lms", "scorm", "bridge.js")) as f:
		return f.read().strip().rstrip(";")


def redirect_legacy_path(path: str) -> Response:
	"""/scorm/<course>/<folder>/<rest> and /files/scorm/..., the URLs packages had before they
	got their own record: a play URL for the session user, when they may open the package."""
	parts = path.split("/", 4) if path.startswith("files/") else ["", *path.split("/", 3)]
	if len(parts) < 4 or not parts[2] or not parts[3]:
		raise frappe.PageDoesNotExistError
	legacy_path = f"/scorm/{parts[2]}/{parts[3]}"
	rows = frappe.get_all("LMS SCORM Package", {"legacy_path": legacy_path}, ["name", "legacy_path"])
	# The database compares without case; the old folders on disk did not.
	package = next((row.name for row in rows if row.legacy_path == legacy_path), None)
	if not package:
		raise frappe.PageDoesNotExistError
	lessons = [get_chapter_lesson(chapter) for chapter in get_chapters(package)]
	lesson = check_access(package, lessons)
	rest = parts[4] if len(parts) > 4 else ""
	location = get_play_prefix(package, lesson) + quote(rest, safe="/")
	query = frappe.local.request.query_string.decode() if getattr(frappe.local, "request", None) else ""
	return werkzeug.utils.redirect(location + (f"?{query}" if query else ""), 302)


def get_chapters(package: str) -> list[str]:
	return frappe.get_all("Course Chapter", {"scorm": package}, pluck="name", order_by="name asc")


def get_chapter_lesson(chapter: str) -> str | None:
	from lms.lms.doctype.course_chapter.course_chapter import get_scorm_lesson

	return get_scorm_lesson(chapter)


def redirect_old_file_urls() -> None:
	"""before_request: /files/ never reaches the page renderers, so the old /files/scorm/
	URLs are answered here."""
	request = getattr(frappe.local, "request", None)
	if not request or not request.path.startswith("/files/scorm/"):
		return
	raise HTTPException(response=render(request.path.strip("/")))
