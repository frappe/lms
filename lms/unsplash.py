# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from urllib.parse import quote, urlencode

import frappe
from frappe.utils.password import get_decrypted_password

base_url = "https://api.unsplash.com"

# Bounds how long an image search can hold the worker if Unsplash stops responding.
REQUEST_TIMEOUT_SECONDS = 10


def get_by_keyword(keyword):
	data = make_unsplash_request(f"/search/photos?query={quote(keyword)}")
	return (data or {}).get("results") or []


def get_list():
	return make_unsplash_request("/photos") or []


def get_random(params=None):
	return make_unsplash_request(f"/photos/random?{urlencode(params or {})}")


def make_unsplash_request(path):
	"""Return None when the integration is unconfigured. Callers that hand the
	result to the UI must coerce that to an empty result; an unconfigured site
	is the default, not an error."""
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
