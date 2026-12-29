"""Frappe v17 functions LMS uses, with the v16 equivalent where v16 has none. Delete with v16 support."""

from urllib.parse import quote

import frappe
from werkzeug.wrappers import Response

try:
	from frappe.core.doctype.user.user import get_signup_limit
except ImportError:

	def get_signup_limit() -> int:
		"""v16 has no per-minute sign-up setting; 500 is the v17 default."""
		return 500


try:
	from frappe.sessions import hash_sid
except ImportError:

	def hash_sid(sid: str) -> str:
		"""Older v16 releases store the session ID as it is."""
		return sid


try:
	from frappe.translate import get_translation_version
except ImportError:
	from frappe.utils import get_build_version as get_translation_version

try:
	from frappe.utils.response import x_accel_response
except ImportError:

	def x_accel_response(path: str, filename: str, mime_type: str, as_attachment: bool) -> Response:
		"""Let nginx send the file at the nginx-internal ``path``."""
		response = Response()
		response.headers["X-Accel-Redirect"] = quote(frappe.utils.encode(path))
		response.headers["Accept-Ranges"] = "bytes"
		response.headers["Content-Type"] = mime_type
		response.headers["Cache-Control"] = "private,max-age=3600,stale-while-revalidate=86400"
		if as_attachment:
			response.headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(filename)}"
		return response


try:
	from frappe.website.doctype.website_settings.website_settings import get_signup_roles
except ImportError:

	def get_signup_roles() -> list[str]:
		"""v16 has one sign-up role, in Portal Settings."""
		role = frappe.db.get_single_value("Portal Settings", "default_role")
		return [role] if role else []


__all__ = [
	"get_signup_limit",
	"get_signup_roles",
	"get_translation_version",
	"hash_sid",
	"x_accel_response",
]
