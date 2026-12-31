# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from urllib.parse import quote

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils.password import get_decrypted_password

from lms.lms.learner_methods import allow_learners

base_url = "https://api.unsplash.com"

# Bounds how long an image search can hold the worker if Unsplash stops responding.
REQUEST_TIMEOUT_SECONDS = 10
# Each uncached call spends one request of the site's key (50 an hour on a demo key).
CACHE_SECONDS = 24 * 60 * 60


@allow_learners
@frappe.whitelist(methods=["GET"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
def get_photos(keyword: str | None = None) -> list[dict]:
	"""Unsplash photos for the cover image picker, matching `keyword` or the latest. Any signed-in user may
	call: profile covers use it. Answers are cached a day, so the site's key is spent once per keyword."""
	keyword = (keyword or "").strip().lower()
	cache_key = f"unsplash_photos:{keyword}"
	photos = frappe.cache.get_value(cache_key)
	if not photos:
		photos = get_by_keyword(keyword) if keyword else get_list()
		# Only a non-empty result: an unconfigured site must start working once the key is added.
		if photos:
			frappe.cache.set_value(cache_key, photos, expires_in_sec=CACHE_SECONDS)
	return photos


def get_by_keyword(keyword: str) -> list[dict]:
	data = make_unsplash_request(f"/search/photos?query={quote(keyword)}")
	return (data or {}).get("results") or []


def get_list() -> list:
	return make_unsplash_request("/photos") or []


def make_unsplash_request(path: str) -> list | None:
	"""Return None when the integration is unconfigured. Callers that hand the
	result to the UI must coerce that to an empty result; an unconfigured site
	is the default, not an error."""
	if not frappe.db.get_single_value("LMS Settings", "unsplash_access_key"):
		return
	unsplash_access_key = get_decrypted_password(
		"LMS Settings", "LMS Settings", "unsplash_access_key", raise_exception=False
	)
	if not unsplash_access_key:
		return

	import requests

	url = f"{base_url}{path}"
	res = requests.get(
		url,
		headers={
			"Accept-Version": "v1",
			"Authorization": f"Client-ID {unsplash_access_key}",
		},
		timeout=REQUEST_TIMEOUT_SECONDS,
	)
	res.raise_for_status()
	data = res.json()
	return data
