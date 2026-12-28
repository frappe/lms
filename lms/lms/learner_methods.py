"""Which LMS methods a learner may call."""

from collections.abc import Callable

import frappe


def allow_learners(method: Callable) -> Callable:
	"""Open a whitelisted method to learners, who are Website Users. Goes above
	`@frappe.whitelist`; `allow_guest` methods are open to them already.

	Frappe v17 refuses Website Users every other method, as hooks.py asks with
	`enforce_website_user_check`. v16 has no such check and `allow_website_user` is a TypeError
	there, so on v16 this does nothing and each method's own checks decide."""
	getattr(frappe, "website_user_methods", set()).add(method)
	return method
