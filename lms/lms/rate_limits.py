from collections.abc import Callable
from functools import wraps

import frappe
from frappe.rate_limiter import rate_limit


def limit_action(limit: int, seconds: int, key: str | None = None) -> Callable:
	"""Count one action of each user, whichever request leads to it.

	Frappe 15 names a limit's counter after the request, so two actions that arrive
	through `frappe.client.insert` would share one."""

	def decorator(fn):
		limited = rate_limit(key=key, limit=limit, seconds=seconds, user_based=True)(fn)

		@wraps(fn)
		def wrapper():
			form = frappe.local.form_dict
			frappe.local.form_dict = frappe._dict(form, cmd=f"{fn.__module__}.{fn.__name__}")
			try:
				return limited()
			finally:
				frappe.local.form_dict = form

		return wrapper

	return decorator
