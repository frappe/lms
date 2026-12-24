"""An evaluator's own Google Calendar: connect it with OAuth, rename it, disconnect it."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr, get_email_address, get_fullname
from frappe.utils.password import get_decrypted_password, remove_encrypted_password

from lms.lms.roles import Member, Role


def get_evaluator_calendar(evaluator: str) -> frappe._dict | None:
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


def request_google_access_token(settings: Document, calendar: str) -> dict:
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


def refuse_calendar_for_staff(doc: Document, method: str | None = None) -> None:
	"""Google Calendar validate: LMS takes the record naming a staff member as that person's own,
	so only they or a Moderator may make it."""
	if not doc.has_value_changed("user") or doc.user == frappe.session.user or Member().is_moderator:
		return
	if Member(doc.user).is_staff:
		frappe.throw(
			_("Only {0} can connect their Google Calendar.").format(get_fullname(doc.user)),
			frappe.PermissionError,
		)


def is_google_calendar_enabled() -> bool:
	settings = frappe.get_cached_doc("Google Settings")
	# The same three GoogleCalendar.validate needs before it lets a calendar save.
	return bool(settings.enable and settings.client_id and settings.client_secret)


def get_own_calendar_doc() -> Document:
	"""The caller's Google Calendar, created on first use. Evaluators manage
	only their own; anyone else's goes through Settings."""
	if not is_google_calendar_enabled():
		frappe.throw(
			_("Google Calendar is not set up on this site yet. Ask your site administrator to turn it on.")
		)
	return frappe.get_doc("Google Calendar", ensure_evaluator_calendar())


EVALUATOR_CALENDAR_FIELDS = {"enable", "calendar_name", "push_to_google_calendar"}


@frappe.whitelist(methods=["POST"])
def update_evaluator_calendar(fieldname: str, value: str | int | None = None) -> frappe._dict | None:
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


def rename_own_calendar(current: str, value: object) -> None:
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
def disconnect_evaluator_calendar() -> frappe._dict | None:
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
