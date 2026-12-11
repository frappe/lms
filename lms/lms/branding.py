"""The site's name, logos and web app manifest, which every page reads."""

import json
import os

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils.response import Response

from lms.lms.utils import get_lms_route


def get_file_info(file_url: str) -> dict:
	"""Get file info for the given file URL."""
	file_info = frappe.db.get_value(
		"File", {"file_url": file_url}, ["file_name", "file_size", "file_url"], as_dict=1
	)
	return file_info


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - returns the site name and logos every public page already shows
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60)
def get_branding() -> dict:
	"""The site's name and logos from Website Settings."""
	fields = ["app_name"]
	image_fields = ["banner_image", "footer_logo", "favicon", "app_logo"]
	fields = fields + image_fields
	settings = frappe._dict()

	for field in fields:
		value = frappe.get_cached_value("Website Settings", None, field)
		if field in image_fields and value:
			# A logo kept as an asset path has no File row; send its URL so it is not lost.
			file_info = get_file_info(value) or {"file_name": value.rsplit("/", 1)[-1], "file_url": value}
			settings.update({field: json.loads(json.dumps(file_info))})
		else:
			settings.update({field: value})

	return settings


BUNDLED_PWA_ICONS = [
	{
		"src": f"/assets/lms/frontend/manifest/manifest-icon-{size}.maskable.png",
		"sizes": f"{size}x{size}",
		"type": "image/png",
		"purpose": "any",
	}
	for size in (192, 512)
]


# The smallest icon a browser accepts for installing a PWA.
MIN_PWA_ICON_SIZE = 192


def get_app_logo_icons() -> list[dict]:
	"""Website Settings' app_logo as the "any" icon, at the size read from the file. Only a
	square of at least MIN_PWA_ICON_SIZE: a wide wordmark or a favicon would be stretched
	or blurred, and it replaces both bundled icons."""
	logo = frappe.db.get_single_value("Website Settings", "app_logo")
	if not logo or not logo.startswith("/files/"):
		return []
	public_files = os.path.realpath(frappe.get_site_path("public", "files"))
	path = os.path.realpath(frappe.get_site_path("public", logo.lstrip("/")))
	if not path.startswith(public_files + os.sep):
		return []

	from PIL import Image

	try:
		with Image.open(path) as image:
			width, height = image.size
			mime = Image.MIME.get(image.format)
	except OSError:
		return []
	if width != height or width < MIN_PWA_ICON_SIZE or not mime:
		return []
	return [{"src": logo, "sizes": f"{width}x{height}", "type": mime, "purpose": "any"}]


# nosemgrep: security.guest-whitelisted-method - pre-existing grant; the manifest is public by design and reads only Website Settings branding. Flagged because semgrep ci re-scans the whole function when its body changes.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60)
def get_pwa_manifest() -> Response:
	"""Web app manifest for installing the LMS as a PWA."""
	title = frappe.db.get_single_value("Website Settings", "app_name") or "Frappe Learning"
	route = get_lms_route()

	# `display` was absent, so it defaulted to "browser" and the installed app
	# launched inside full browser chrome — the one thing installing is meant to
	# remove. Everything else here follows from actually being standalone: a
	# `scope` so in-app navigation stays in the app, a stable `id` so a changed
	# start_url is not treated as a different app, and colours so the OS paints
	# its own surfaces to match instead of flashing white.
	#
	# theme_color matches the light-mode `theme-color` meta in index.html. A
	# manifest carries a single value, so the light one wins here and the meta
	# tags keep handling the light/dark split.
	manifest = {
		"id": route,
		"name": title,
		"short_name": title,
		"description": "Easy to use, 100% open source Learning Management System",
		"start_url": route,
		"scope": route,
		"display": "standalone",
		"orientation": "portrait",
		"theme_color": "#FFFFFF",
		"background_color": "#FFFFFF",
		# Split by purpose rather than the previous combined "maskable any": a
		# maskable icon is drawn with its edges cropped to the platform's shape,
		# so reusing one image for both gives a clipped icon wherever the "any"
		# slot is used. banner_image is a wide banner, so it is never an icon.
		"icons": [
			*(get_app_logo_icons() or BUNDLED_PWA_ICONS),
			{
				"src": "/assets/lms/frontend/manifest/manifest-icon-512.maskable.png",
				"sizes": "512x512",
				"type": "image/png",
				"purpose": "maskable",
			},
		],
	}

	return Response(json.dumps(manifest), status=200, content_type="application/manifest+json")
