"""The voice server: where it is, and how this site proves who it is to it.

Frappe Cloud sites use Frappe's voice server with no setup. No shared secret sits in site config,
where every site admin could read it. Instead the site asks for a pass that names it:

1. The site sends its own name and a one-time code to the server's /pass.
2. The server calls the site back at that name, here at `confirm_code`. Only Frappe Cloud
   serves those names, so only the real site can say "yes, I sent that code".
3. The server answers with a pass signed for this site, valid for a day. The site sends it
   with every /tts and /stt request, and the server counts and limits each site's calls.

`lms_local_tts_url` points a site at a voice server of its own; set empty, voice is off.
A server of one's own may keep a shared secret instead, `lms_voice_token`.
"""

import time
from typing import Any

import frappe
import requests
from frappe.rate_limiter import rate_limit

DEFAULT_SERVER = "https://learningvoice.frappe.io"
# The names only Frappe Cloud serves, kept in step with SITE_ENDINGS in scripts/kokoro_server.py.
SITE_ENDINGS = (".frappe.cloud", ".erpnext.com", ".frappehr.com")

PASS_KEY = "lms_voice_pass"
# Set on each voice call: the hourly renewal runs only on sites that used voice lately.
USED_KEY = "lms_voice_used"
USED_SECONDS = 7 * 24 * 60 * 60
CODE_SECONDS = 60
# A pass is renewed in the background once it has less than this left, and dropped
# PASS_MARGIN_SECONDS before it expires, so a request never carries a stale one.
RENEW_SECONDS = 60 * 60
PASS_MARGIN_SECONDS = 5 * 60
# Hosted voices a site pays for itself, which stay its voice when it has a key for one.
HOSTED_KEYS = ("deepinfra_api_key", "sarvam_api_key")


class VoiceNotReady(frappe.ValidationError):
	pass


def server_url() -> str | None:
	"""The voice server this site uses, or None when voice runs in the browser or a hosted service."""
	if "lms_local_tts_url" in frappe.conf:
		return (frappe.conf.get("lms_local_tts_url") or "").rstrip("/") or None
	if any(frappe.conf.get(key) for key in HOSTED_KEYS):
		return None
	return DEFAULT_SERVER if frappe.local.site.endswith(SITE_ENDINGS) else None


def post(path: str, *, timeout: float, headers: dict | None = None, **kwargs: Any) -> requests.Response:
	"""POST to the voice server as this site. A refused pass is renewed, and the call made once more
	when this is a background job."""
	url = f"{server_url()}{path}"
	response = requests.post(url, headers={**(headers or {}), **_auth()}, timeout=timeout, **kwargs)
	if response.status_code == 401 and _uses_pass():
		# The server restarted with a new signing key, or blocked and unblocked the site.
		frappe.cache.delete_value(PASS_KEY)
		response = requests.post(url, headers={**(headers or {}), **_auth()}, timeout=timeout, **kwargs)
	return response


def renew_pass() -> None:
	"""Ask the voice server for a new pass and keep it. A background job on web requests: the server
	calls this site back while it waits, and a web worker waiting here could leave none to answer."""
	code = frappe.generate_hash(length=32)
	# nosemgrep: frappe-cache-breaks-multitenancy - _code_key adds the site prefix; delete_value cannot say if the key was there
	frappe.cache.set(_code_key(code), 1, ex=CODE_SECONDS)
	# The pass still held marks this as the site's own renewal, which others cannot block.
	kept = frappe.cache.get_value(PASS_KEY)
	headers = {"Authorization": f"Bearer {kept['pass']}"} if kept else {}
	try:
		response = requests.post(
			f"{DEFAULT_SERVER}/pass",
			json={"site": frappe.local.site, "code": code},
			headers=headers,
			timeout=20,
		)
	finally:
		frappe.cache.delete(_code_key(code))
	if not response.ok:
		frappe.log_error(f"Voice pass refused: {response.status_code}", response.text[:1000])
		return
	answer = response.json()
	expires_at = time.time() + int(answer["expires_in"])
	lifetime = int(answer["expires_in"]) - PASS_MARGIN_SECONDS
	if lifetime > 0:
		frappe.cache.set_value(
			PASS_KEY, {"pass": answer["pass"], "expires_at": expires_at}, expires_in_sec=lifetime
		)


# nosemgrep: security.guest-whitelisted-method - the voice machine calls this without a login; it only says yes once to a code this site just sent
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=60)
def confirm_code(code: str) -> bool:
	"""The voice server asking whether this site just sent `code`. Each code answers yes once."""
	if not isinstance(code, str) or not code.isalnum():
		return False
	return frappe.cache.delete(_code_key(code)) == 1


def keep_pass_fresh() -> None:
	"""Hourly. Renew the pass in its last 12 hours, so a quiet spell or a refused hour doesn't
	leave the next learner without voice while a new one is fetched."""
	if not _uses_pass() or not frappe.cache.get_value(USED_KEY):
		return
	kept = frappe.cache.get_value(PASS_KEY)
	if not kept or kept["expires_at"] - time.time() <= 12 * RENEW_SECONDS:
		renew_pass()


def _auth() -> dict[str, str]:
	token = frappe.conf.get("lms_voice_token")
	if token:
		return {"Authorization": f"Bearer {token}"}
	if not _uses_pass():
		return {}  # a voice server of the site's own, open on its local interface
	return {"Authorization": f"Bearer {_site_pass()}"}


def _uses_pass() -> bool:
	return server_url() == DEFAULT_SERVER and not frappe.conf.get("lms_voice_token")


def _site_pass() -> str:
	"""This site's pass, from Redis so every worker shares it. Renewed ahead of its expiry."""
	frappe.cache.set_value(USED_KEY, 1, expires_in_sec=USED_SECONDS)
	kept = frappe.cache.get_value(PASS_KEY)
	if kept and kept["expires_at"] - time.time() > RENEW_SECONDS:
		return kept["pass"]
	if getattr(frappe.local, "request", None) is None:
		renew_pass()
		kept = frappe.cache.get_value(PASS_KEY)
	else:
		frappe.enqueue(
			"lms.lms.ai.voice.renew_pass", queue="short", job_id="lms_voice_pass", deduplicate=True
		)
	if not kept:
		frappe.throw(frappe._("Voice is getting ready. Try again in a moment."), VoiceNotReady)
	return kept["pass"]


def _code_key(code: str) -> str:
	return frappe.cache.make_key(f"lms_voice_code:{code}")
