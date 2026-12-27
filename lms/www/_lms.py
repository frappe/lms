import frappe
from frappe.core.api.file import get_file_chunk_size, get_max_file_size
from frappe.translate import get_user_lang
from frappe.utils import get_system_timezone
from frappe.utils.telemetry import capture

from lms.lms.compat import get_translation_version
from lms.lms.page_meta import get_meta
from lms.lms.uploads import frappe_takes_upload_chunks
from lms.lms.utils import (
	get_lms_path,
	resolve_text_direction,
	warn_if_lms_path_differs_from_routes,
)

no_cache = 1


def get_context() -> frappe._dict:
	context = frappe._dict()
	context.boot = get_boot()

	app_path = frappe.form_dict.get("app_path")
	favicon = frappe.db.get_single_value("Website Settings", "favicon") or "/assets/lms/frontend/favicon.png"
	title = frappe.db.get_single_value("Website Settings", "app_name") or "Frappe Learning"

	context.meta = get_meta(app_path, title, favicon)
	context.title = title
	context.favicon = favicon

	capture("active_site", "lms")
	return context


def get_boot() -> frappe._dict:
	warn_if_lms_path_differs_from_routes()
	lang = get_user_lang()

	return frappe._dict(
		{
			"read_only_mode": frappe.flags.read_only,
			"csrf_token": frappe.sessions.get_csrf_token(),
			"max_file_size": get_max_file_size(),
			"file_chunk_size": get_file_chunk_size(),
			"frappe_takes_upload_chunks": frappe_takes_upload_chunks(),
			"site_name": frappe.local.site,
			"lms_path": get_lms_path(),
			"lang": lang,
			"text_direction": resolve_text_direction(lang),
			"translations_version": get_translation_version(),
			"date_format": frappe.get_system_settings("date_format"),
			"timezone": {"system": get_system_timezone()},
		}
	)
