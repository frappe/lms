"""Connecting an evaluator's Google Calendar with OAuth."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from lms.lms.evaluations.google_calendar import (
	EVALUATOR_CALENDAR_CACHE,
	GOOGLE_TOKEN_CHECK_CACHE,
	get_own_calendar_doc,
	get_pending_sign_in,
	set_pending_sign_in,
)
from lms.lms.evaluations.jobs import FAILED_INVITES_CACHE
from lms.lms.utils import get_lms_route


@frappe.whitelist(methods=["POST"])
def authorize_evaluator_calendar() -> dict[str, str]:
	"""Start Google sign-in for the caller's own calendar.

	Frappe's authorize_access needs write permission, which an evaluator has only on a
	calendar they created, and an admin may have created theirs. The redirect URI
	must stay Frappe's callback, since that is the one registered with Google; lms
	overrides the callback (see google_calendar_callback) to finish the flow for them.
	"""
	from frappe.integrations.doctype.google_calendar.google_calendar import get_authentication_url

	calendar = get_own_calendar_doc()
	# Keyed by user, unlike Frappe's single shared slot, so two people signing
	# in at once can't swap calendars. It expires so an abandoned sign-in can't
	# capture a later one started from the desk. Google hands `state` back, so the
	# callback knows the code came from this sign-in and not from a link someone
	# sent with a code for their own Google account.
	state = frappe.generate_hash(length=32)
	set_pending_sign_in(frappe.session.user, {"calendar": calendar.name, "state": state})

	client_id = frappe.get_cached_doc("Google Settings").client_id
	auth = get_authentication_url(client_id=client_id, redirect_uri=google_callback_uri())
	parts = urlsplit(auth["url"])
	params = dict(parse_qsl(parts.query, keep_blank_values=True))
	# Without select_account, multi-account browsers silently pick the default account
	# (authuser=0), which fails on domain-restricted Workspace apps and blocks switching
	# after Disconnect.
	params["prompt"] = "select_account consent"
	params["state"] = state
	auth["url"] = urlunsplit(parts._replace(query=urlencode(params)))
	return auth


@frappe.whitelist(methods=["POST"])
def authorize_google_calendar_access(g_calendar: str, reauthorize: bool = False) -> dict | None:
	"""Overrides Frappe's authorize_access, so a Desk sign-in carries a `state` too and
	google_calendar_callback can refuse a code from another sign-in. Needs write on the calendar."""
	from frappe.integrations.doctype.google_calendar import google_calendar as frappe_google_calendar

	calendar = frappe.get_doc("Google Calendar", g_calendar)
	calendar.check_permission("write")
	if calendar.authorization_code and not cint(reauthorize):
		# Exchanges the stored code; no code comes in from Google here.
		return frappe_google_calendar.authorize_access(g_calendar)

	state = frappe.generate_hash(length=32)
	set_pending_sign_in(
		frappe.session.user,
		{"calendar": calendar.name, "state": state, "location": calendar.get_url()},
	)
	client_id = frappe.get_cached_doc("Google Settings").client_id
	auth = frappe_google_calendar.get_authentication_url(
		client_id=client_id, redirect_uri=google_callback_uri()
	)
	auth["url"] += f"&state={state}"
	return auth


def google_callback_uri() -> str:
	from frappe.integrations.doctype.google_calendar.google_calendar import google_callback
	from frappe.utils import get_request_site_address

	return (
		f"{get_request_site_address(full_address=True)}"
		f"/api/method/{google_callback.__module__}.{google_callback.__qualname__}"
	)


# Google's OAuth redirect lands here as a GET; the pending sign-in state guards it.
@frappe.whitelist(methods=["GET"])
def google_calendar_callback(code: str | None = None, state: str | None = None) -> None:
	"""Overrides Frappe's google_callback, which saves any code onto the calendar a Desk user
	last started authorising. Every sign-in, from the Slots tab or Desk, must hand back the
	`state` it started with, and the calendar must be the caller's or writable by them."""
	import secrets

	user = frappe.session.user
	pending = get_pending_sign_in(user) if user != "Guest" else None
	# A wrong or missing state is not this sign-in: the pending one is kept, so a
	# forged link neither connects someone else's Google account nor cancels it.
	if not (pending and state and secrets.compare_digest(state, pending["state"])):
		frappe.throw(_("Start the Google Calendar sign-in again."), frappe.PermissionError)

	frappe.cache.delete_value(f"{EVALUATOR_CALENDAR_CACHE}:{user}")
	calendar = frappe.get_doc("Google Calendar", pending["calendar"])
	from_slots_tab = "location" not in pending
	if from_slots_tab and calendar.user != user:
		frappe.throw(_("This calendar is not yours."), frappe.PermissionError)
	if not from_slots_tab:
		calendar.check_permission("write")

	authorized = bool(code) and save_calendar_tokens(
		calendar, code, google_callback_uri(), connect=from_slots_tab
	)
	if authorized:
		# Google comes back with a GET, whose writes Frappe rolls back unless told
		# to commit. Lost, the calendar would stay disconnected, and Google's code
		# is single use.
		frappe.local.flags.commit = True

	location = pending.get("location") or get_lms_route(
		f"user/{frappe.db.get_value('User', user, 'username')}/slots"
	)
	if not authorized:
		location += "?calendar=failed"
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = location


def save_calendar_tokens(calendar: Document, code: str, redirect_uri: str, connect: bool = True) -> bool:
	"""Swap Google's one-time code for a refresh token, as Frappe's authorize_access
	does. `connect` turns the calendar and its push on, as the Slots tab's Connect means."""
	import requests
	from frappe.integrations.google_oauth import GoogleOAuth

	settings = frappe.get_cached_doc("Google Settings")
	try:
		response = requests.post(
			GoogleOAuth.OAUTH_URL,
			data={
				"code": code,
				"client_id": settings.client_id,
				"client_secret": settings.get_password(fieldname="client_secret", raise_exception=False),
				"redirect_uri": redirect_uri,
				"grant_type": "authorization_code",
			},
			timeout=30,
		).json()
	except Exception:
		frappe.log_error(title="Google Calendar authorization failed")
		return False

	if not response.get("refresh_token"):
		frappe.log_error(title="Google Calendar authorization failed", message=frappe.as_json(response))
		return False

	calendar.authorization_code = code
	calendar.refresh_token = response["refresh_token"]
	if connect:
		# Connect is the only switch the Slots tab offers, and bookings need both on.
		calendar.enable = 1
		calendar.push_to_google_calendar = 1
	frappe.cache.delete_value(f"{GOOGLE_TOKEN_CHECK_CACHE}:{calendar.name}")
	# Bookings that failed on the old sign-in are tried again at the next run, not a day later.
	frappe.cache.delete_keys(FAILED_INVITES_CACHE)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own calendar, checked in google_calendar_callback
	calendar.save(ignore_permissions=True)
	return True
