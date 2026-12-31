from collections.abc import Callable
from functools import wraps

import frappe
from frappe.rate_limiter import rate_limit


def limit_action(**options) -> Callable:
	"""`rate_limit` for an action rather than an endpoint. Frappe 15 names the counter after
	the request, so two actions in one request, or two sent through `frappe.client.insert`,
	would share it."""

	def decorator(fn):
		limited = rate_limit(**options)(fn)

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
