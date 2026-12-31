from typing import Any
from urllib.parse import urlparse

import frappe
import requests
from frappe import _
from frappe.utils import validate_url
from frappe.utils.safe_exec import BlockedRequest, get_safe_request_session
from requests.adapters import Retry

USER_AGENT = "Flow-Knowledge/1.0"


def fetch(method: str, url: str, **kwargs: Any) -> requests.Response:
	"""One request that Frappe keeps, with each redirect it follows, to public addresses."""
	session = get_safe_request_session()
	# Frappe tries five times; someone is waiting for this answer.
	session.get_adapter(url).max_retries = Retry(total=0, read=False)
	options = {"allow_redirects": False, "timeout": 15, **kwargs}
	return session.request(method, url, headers={"User-Agent": USER_AGENT}, **options)


def get_final_address(url: str) -> str:
	"""Where the address really leads: Flow refuses a page that redirects."""
	url = (url or "").strip()
	if not validate_url(url, valid_schemes=("http", "https")) or not urlparse(url).hostname:
		frappe.throw(_("Enter a full web address, starting with https://."))
	try:
		return fetch("HEAD", url, allow_redirects=True).url
	except (BlockedRequest, UnicodeError):
		frappe.throw(_("This page could not be found, or it is not public."))
	except requests.RequestException:
		return url
