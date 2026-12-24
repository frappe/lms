from collections.abc import Callable
from functools import wraps
from typing import Any

import frappe
from frappe import _


def rate_limit_per_user(limit: int, seconds: int) -> Callable[[Callable], Callable]:
	"""Like frappe.rate_limiter.rate_limit, but counted per signed-in user: that one counts per
	IP, and its `user_based` flag is missing from older Frappe. Guests share no user, so they
	count per IP. Web requests only, as there."""

	def decorator(fn: Callable) -> Callable:
		@wraps(fn)
		def wrapper(*args: Any, **kwargs: Any) -> Any:
			if frappe.request:
				caller = frappe.session.user
				if caller == "Guest":
					caller = f"ip:{frappe.local.request_ip}"
				key = frappe.cache.make_key(f"lms:rate:{fn.__name__}:{caller}")
				calls = frappe.cache.incr(key)
				if calls == 1 or frappe.cache.ttl(key) < 0:
					frappe.cache.expire(key, seconds)
				if calls > limit:
					frappe.throw(_("Too many requests. Try again later."), frappe.TooManyRequestsError)
			return fn(*args, **kwargs)

		return wrapper

	return decorator
