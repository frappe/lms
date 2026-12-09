"""An evaluator's own Google Calendar: connect it with OAuth, rename it, disconnect it."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, get_email_address
from frappe.utils.password import get_decrypted_password, remove_encrypted_password

from lms.lms.roles import Role
from lms.lms.utils import get_lms_route


def get_evaluator_calendar(evaluator: str):
	"""Read-only. Provisioning moved to ensure_evaluator_calendar: creating a
	Google Calendar document is a write, and this runs on a plain GET of the
	profile page."""
	calendar = frappe.db.get_value(
		"Google Calendar",
		{"user": evaluator},
		["name", "enable", "calendar_name", "push_to_google_calendar", "refresh_token"],
		as_dict=1,
	)
	if not calendar:
		return None

	# Authorised means Google gave a refresh token. An authorization code alone
	# is left behind when the token exchange fails, and sends nothing.
	calendar.is_authorized = bool(calendar.pop("refresh_token"))
	# Connected means bookings reach Google. Only the owner's page asks Google
	# whether the token still works; nobody else is shown the calendar section.
	calendar.connected = bool(
		calendar.is_authorized
		and calendar.enable
		and calendar.push_to_google_calendar
		and (evaluator != frappe.session.user or google_still_authorizes(calendar.name))
	)
	return calendar


GOOGLE_TOKEN_CHECK_CACHE = "lms_google_calendar_token_ok"


def google_still_authorizes(calendar: str) -> bool:
	"""A token revoked from the Google account, or expired, stays stored here.
	Asking Google for an access token is the only way to tell, so the answer is
	cached rather than asked on every page load."""
	key = f"{GOOGLE_TOKEN_CHECK_CACHE}:{calendar}"
	cached = frappe.cache.get_value(key)
	if cached is not None:
		return bool(cached)

	settings = frappe.get_cached_doc("Google Settings")
	try:
		response = request_google_access_token(settings, calendar)
	except Exception:
		# Google out of reach is not Google saying no. Ask again in a minute,
		# not on every load while each try waits out the timeout.
		frappe.cache.set_value(key, 1, expires_in_sec=60)
		return True

	valid = response.get("error") != "invalid_grant"
	frappe.cache.set_value(key, int(valid), expires_in_sec=600)
	return valid


def request_google_access_token(settings, calendar: str) -> dict:
	import requests
	from frappe.integrations.google_oauth import GoogleOAuth

	return requests.post(
		GoogleOAuth.OAUTH_URL,
		data={
			"client_id": settings.client_id,
			"client_secret": settings.get_password(fieldname="client_secret", raise_exception=False),
			"refresh_token": get_decrypted_password(
				"Google Calendar", calendar, "refresh_token", raise_exception=False
			),
			"grant_type": "refresh_token",
		},
		timeout=5,
	).json()


def is_google_calendar_enabled() -> bool:
	settings = frappe.get_cached_doc("Google Settings")
	# The same three GoogleCalendar.validate needs before it lets a calendar save.
	return bool(settings.enable and settings.client_id and settings.client_secret)


def get_own_calendar_doc():
	"""The caller's Google Calendar, created on first use. Evaluators manage
	only their own; anyone else's goes through Settings."""
	if not is_google_calendar_enabled():
		frappe.throw(
			_("Google Calendar is not set up on this site yet. Ask your site administrator to turn it on.")
		)
	return frappe.get_doc("Google Calendar", ensure_evaluator_calendar())


EVALUATOR_CALENDAR_FIELDS = {"enable", "calendar_name", "push_to_google_calendar"}


@frappe.whitelist(methods=["POST"])
def update_evaluator_calendar(fieldname: str, value: str | int | None = None):
	"""Save one setting of the caller's own Google Calendar. Evaluators are
	portal users with no write permission on Google Calendar, so this is their
	only way to change it, and it never reaches anyone else's."""
	if fieldname not in EVALUATOR_CALENDAR_FIELDS:
		frappe.throw(_("{0} cannot be changed.").format(fieldname))

	calendar = get_own_calendar_doc()
	if fieldname == "calendar_name":
		rename_own_calendar(calendar.name, value)
	else:
		calendar.set(fieldname, 1 if cint(value) else 0)
		# nosemgrep: lms-unjustified-ignore-permissions - own calendar only (get_own_calendar_doc); portal evaluators have no Google Calendar write permission
		calendar.save(ignore_permissions=True)
	return get_evaluator_calendar(frappe.session.user)


def rename_own_calendar(current: str, value) -> None:
	"""The calendar's name is its record name (autoname field:calendar_name),
	so changing it is a rename, as in Settings."""
	value = cstr(value).strip()
	if not value:
		frappe.throw(_("Give your calendar a name."))
	if len(value) > 140:
		frappe.throw(_("Keep the calendar name under 140 characters."))
	if value == current:
		return
	if frappe.db.exists("Google Calendar", value):
		frappe.throw(_("Another calendar already has this name. Pick a different one."))

	rename_on_google(current, value)

	# A sign-in started before the rename finishes against the calendar by name.
	# Read first: renaming clears the cache.
	pending = get_pending_sign_in(frappe.session.user)
	signing_in = bool(pending) and pending["calendar"] == current
	# The token check is cached by name too; without it the next load asks Google.
	token_key = f"{GOOGLE_TOKEN_CHECK_CACHE}:{current}"
	token_ok = frappe.cache.get_value(token_key)
	token_ttl = frappe.cache.ttl(frappe.cache.make_key(token_key))

	from frappe.model.rename_doc import rename_doc

	# nosemgrep: lms-unjustified-ignore-permissions - own calendar only (get_own_calendar_doc); portal evaluators have no Google Calendar write permission
	rename_doc("Google Calendar", current, value, ignore_permissions=True, show_alert=False)

	if signing_in:
		set_pending_sign_in(frappe.session.user, {**pending, "calendar": value})
	frappe.cache.delete_value(token_key)
	if token_ok is not None and token_ttl > 0:
		frappe.cache.set_value(f"{GOOGLE_TOKEN_CHECK_CACHE}:{value}", token_ok, expires_in_sec=token_ttl)


def rename_on_google(current: str, value: str) -> None:
	"""Frappe names the Google calendar only when it first creates it, so a later
	rename has to reach Google too. Done first: if Google refuses, nothing changes."""
	calendar = frappe.db.get_value(
		"Google Calendar", current, ["google_calendar_id", "refresh_token"], as_dict=True
	)
	if not (calendar.google_calendar_id and calendar.refresh_token):
		# Not on Google yet; it is created there under the new name.
		return

	from frappe.integrations.doctype.google_calendar.google_calendar import get_google_calendar_object

	try:
		google_calendar, _account = get_google_calendar_object(current)
		google_calendar.calendars().patch(
			calendarId=calendar.google_calendar_id, body={"summary": value}
		).execute()
	except Exception:
		frappe.log_error(title=f"Could not rename Google Calendar {current}")
		frappe.throw(_("Google Calendar didn't take the new name. Try again in a few minutes."))


EVALUATOR_CALENDAR_CACHE = "lms_evaluator_calendar_authorization"


def get_pending_sign_in(user: str) -> dict | None:
	pending = frappe.cache.get_value(f"{EVALUATOR_CALENDAR_CACHE}:{user}")
	# A sign-in started before `state` existed was stored as the calendar name
	# alone; it can't be checked, so it is treated as none.
	return pending if isinstance(pending, dict) else None


def set_pending_sign_in(user: str, pending: dict) -> None:
	"""`pending` holds the calendar, the `state` Google hands back, and, for a Desk
	sign-in, the redirect URI it used and the page to land on."""
	frappe.cache.set_value(f"{EVALUATOR_CALENDAR_CACHE}:{user}", pending, expires_in_sec=900)


@frappe.whitelist(methods=["POST"])
def authorize_evaluator_calendar():
	"""Start Google sign-in for the caller's own calendar.

	Frappe's authorize_access checks desk write permission, which portal
	evaluators don't have. The redirect URI must stay Frappe's callback, since
	that is the one registered with Google; lms overrides the callback (see
	google_calendar_callback) to finish the flow for these users.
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
	auth["url"] += f"&state={state}"
	return auth


@frappe.whitelist(methods=["POST"])
def authorize_google_calendar_access(g_calendar: str, reauthorize: bool = False) -> dict | None:
	"""Overrides Frappe's authorize_access, so a Desk sign-in carries a `state` too and
	google_calendar_callback can refuse a code from another sign-in. Needs write on the calendar."""
	from frappe.integrations.doctype.google_calendar import google_calendar as frappe_google_calendar
	from frappe.utils import get_request_site_address

	calendar = frappe.get_doc("Google Calendar", g_calendar)
	calendar.check_permission("write")
	if calendar.authorization_code and not cint(reauthorize):
		# Exchanges the stored code; no code comes in from Google here.
		return frappe_google_calendar.authorize_access(g_calendar)

	# Frappe's own redirect URI, the one Desk users registered with Google.
	google_callback = frappe_google_calendar.google_callback
	redirect_uri = (
		f"{get_request_site_address(full_address=True)}"
		f"?cmd={google_callback.__module__}.{google_callback.__qualname__}"
	)
	state = frappe.generate_hash(length=32)
	set_pending_sign_in(
		frappe.session.user,
		{
			"calendar": calendar.name,
			"state": state,
			"redirect_uri": redirect_uri,
			"location": calendar.get_url(),
		},
	)
	client_id = frappe.get_cached_doc("Google Settings").client_id
	auth = frappe_google_calendar.get_authentication_url(client_id=client_id, redirect_uri=redirect_uri)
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
	from_slots_tab = "redirect_uri" not in pending
	if from_slots_tab and calendar.user != user:
		frappe.throw(_("This calendar is not yours."), frappe.PermissionError)
	if not from_slots_tab:
		calendar.check_permission("write")

	redirect_uri = pending.get("redirect_uri") or google_callback_uri()
	authorized = bool(code) and save_calendar_tokens(calendar, code, redirect_uri, connect=from_slots_tab)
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


def save_calendar_tokens(calendar, code: str, redirect_uri: str, connect: bool = True) -> bool:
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
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own calendar, checked in google_calendar_callback
	calendar.save(ignore_permissions=True)
	return True


@frappe.whitelist(methods=["POST"])
def disconnect_evaluator_calendar():
	"""Revoke and forget the caller's Google token, so a later Connect may use another
	account. `enable` goes off too: bookings check only it and would fail with no token.
	No role gate, so a former evaluator can still revoke."""
	name = frappe.db.get_value("Google Calendar", {"user": frappe.session.user}, "name")
	if not name:
		frappe.throw(_("You have no Google Calendar to disconnect."), frappe.DoesNotExistError)

	token = get_decrypted_password("Google Calendar", name, "refresh_token", raise_exception=False)
	if token:
		revoke_google_token(token)

	for fieldname in ("refresh_token", "authorization_code", "next_sync_token"):
		remove_encrypted_password("Google Calendar", name, fieldname)
	# Not doc.save(): GoogleCalendar.validate refuses while Google Settings is
	# off, and disconnecting has to work then too.
	frappe.db.set_value(
		"Google Calendar",
		name,
		{
			"enable": 0,
			"refresh_token": None,
			"authorization_code": None,
			"next_sync_token": None,
			"google_calendar_id": None,
		},
	)
	frappe.cache.delete_value(f"{GOOGLE_TOKEN_CHECK_CACHE}:{name}")
	return get_evaluator_calendar(frappe.session.user)


GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def revoke_google_token(token: str) -> None:
	"""Best effort: the token is forgotten here whatever Google says, and the
	user can still remove access from their Google account."""
	import requests

	try:
		response = requests.post(GOOGLE_REVOKE_URL, data={"token": token}, timeout=10)
	except Exception:
		frappe.log_error(title="Could not revoke Google Calendar access")
		return
	# 400 invalid_token: Google had already revoked it.
	if response.status_code not in (200, 400):
		frappe.log_error(title="Could not revoke Google Calendar access", message=response.text)


def ensure_evaluator_calendar() -> str:
	"""Create the caller's own Google Calendar record, on demand.

	LMS Evaluators are portal users without create permission on Google
	Calendar (only System Manager / Desk User have it), so it is provisioned on
	their behalf, but only for themselves, and only when they ask for it by
	starting the authorisation flow.
	"""
	frappe.only_for(Role.EVALUATOR)
	user = frappe.session.user

	existing = frappe.db.get_value("Google Calendar", {"user": user}, "name")
	if existing:
		return existing

	calendar = frappe.new_doc("Google Calendar")
	calendar.update({"user": user, "calendar_name": get_email_address(user)})
	frappe.db.savepoint("create_calendar")
	try:
		# nosemgrep: lms-unjustified-ignore-permissions - the caller's own calendar (user is the session user); Desk User's create is not held by every evaluator
		calendar.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback(save_point="create_calendar")
		return frappe.db.get_value("Google Calendar", {"user": user}, "name")

	return calendar.name
