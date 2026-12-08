import json

import frappe
from frappe import _

ALLOWED_PATHS = [
	"/api/method/ping",
	"/api/method/login",
	"/api/method/logout",
	"/api/method/frappe.core.doctype.communication.email.mark_email_as_seen",
	"/api/method/frappe.realtime.get_user_info",
	"/api/method/frappe.realtime.can_subscribe_doc",
	"/api/method/frappe.realtime.can_subscribe_doctype",
	"/api/method/frappe.realtime.has_permission",
	"/api/method/frappe.integrations.oauth2.authorize",
	"/api/method/frappe.integrations.oauth2.approve",
	"/api/method/frappe.integrations.oauth2.get_token",
	# OAuth clients such as frappectl register themselves before the browser sign-in and
	# revoke their token on logout. Frappe gates registration behind OAuth Settings and
	# rate-limits it, so allowing the path here adds nothing a site has not turned on.
	"/api/method/frappe.integrations.oauth2.register_client",
	"/api/method/frappe.integrations.oauth2.revoke_token",
	# ChatGPT and Claude reach the site's MCP server through the gateway, as the signed-in user.
	# A request whose token has expired arrives as a guest. It has to get past this list to
	# Frappe's 401, which tells the gateway to refresh the token; a refusal here is a 403.
	# A user without desk access is offered the document tools only, not the tools that call
	# methods, and those reads and writes are what frappe.client.* below already allows.
	"/api/v2/mcp",
	"/api/method/frappe.www.login.login_via_google",
	"/api/method/frappe.www.login.login_via_github",
	"/api/method/frappe.www.login.login_via_facebook",
	"/api/method/frappe.www.login.login_via_frappe",
	"/api/method/frappe.www.login.login_via_office365",
	"/api/method/frappe.www.login.login_via_salesforce",
	"/api/method/frappe.www.login.login_via_fairlogin",
	"/api/method/frappe.www.login.login_via_keycloak",
	"/api/method/frappe.www.login.custom",
	"/api/method/frappe.integrations.oauth2.openid_profile",
	"/api/method/frappe.website.doctype.web_page_view.web_page_view.make_view_log",
	"/api/method/upload_file",
	"/api/method/frappe.search.web_search",
	"/api/method/frappe.email.queue.unsubscribe",
	"/api/method/frappe.website.doctype.web_form.web_form.accept",
	"/api/method/frappe.core.doctype.user.user.test_password_strength",
	"/api/method/frappe.core.doctype.user.user.update_password",
	"/api/method/frappe.utils.telemetry.pulse.client.is_enabled",
	"/api/method/frappe.client.get_value",
	"/api/method/frappe.client.get_count",
	"/api/method/frappe.client.get",
	"/api/method/frappe.client.insert",
	"/api/method/frappe.client.set_value",
	"/api/method/frappe.client.delete",
	"/api/method/frappe.client.get_list",
	"/api/method/frappe.client.rename_doc",
	# Google sends evaluators back here after Calendar sign-in. lms overrides it
	# (lms.lms.api.google_calendar_callback), which checks the calendar is theirs.
	"/api/method/frappe.integrations.doctype.google_calendar.google_calendar.google_callback",
	"/api/method/frappe.onboarding.get_onboarding_status",
	"/api/method/frappe.utils.print_format.download_pdf",
	"/api/method/frappe.desk.search.search_link",
	"/api/method/frappe.core.doctype.communication.email.make",
	"/api/method/frappe.core.doctype.user.user.reset_password",
	"/api/method/frappe.desk.doctype.notification_log.notification_log.mark_as_read",
	"/api/method/frappe.desk.doctype.notification_log.notification_log.mark_all_as_read",
	"/api/method/frappe.sessions.clear",
	# index.html loads every visitor's UI translations from here.
	"/api/method/frappe.translate.get_boot_translations",
]


def authenticate():
	if not frappe.conf.get("block_endpoints"):
		return

	if frappe.form_dict.cmd:
		path = f"/api/method/{frappe.form_dict.cmd}"
	else:
		path = api_v1_path(frappe.request.path)

	user_type = frappe.db.get_value("User", frappe.session.user, "user_type")
	if user_type == "System User":
		return

	if not path.startswith("/api/"):
		return

	if path.startswith("/lms") or path.startswith("/api/method/lms."):
		return

	if is_server_script_path(path):
		return

	if is_custom_app_endpoint(path):
		return

	if path in ALLOWED_PATHS:
		return
	frappe.throw(_("Access not allowed for this URL: {0}").format(path), frappe.PermissionError)


def api_v1_path(path):
	"""/api/v2/method/<m> as /api/method/<m>, so v2 calls (frappectl uses them) get v1's rules.

	v2 serves the same whitelisted methods, so a method allowed or refused on v1 is
	allowed or refused on v2. v2 document routes are left as they are, refused like
	/api/resource."""
	for prefix in ("/api/v1/method/", "/api/v2/method/"):
		if path.startswith(prefix):
			return "/api/method/" + path[len(prefix) :]
	return path


def is_server_script_path(path):
	endpoint = path.split("/api/method/")[-1]
	if frappe.db.exists("Server Script", {"script_type": "API", "api_method": endpoint, "disabled": 0}):
		return True
	return False


def is_custom_app_endpoint(path):
	allowed_custom_endpoints = frappe.conf.get("allowed_custom_endpoints", [])

	if isinstance(allowed_custom_endpoints, str):
		try:
			parsed = json.loads(allowed_custom_endpoints)
			allowed_custom_endpoints = parsed if isinstance(parsed, list) else [allowed_custom_endpoints]
		except Exception:
			allowed_custom_endpoints = [allowed_custom_endpoints]

	for endpoint in allowed_custom_endpoints:
		if endpoint in path:
			return True
	return False
