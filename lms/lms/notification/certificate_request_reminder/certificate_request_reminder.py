import frappe
from frappe.utils import get_email_address


def get_context(context: frappe._dict) -> dict:
	"""The evaluator is in Bcc: a learner must not see their address."""
	evaluator = context["doc"].evaluator
	return {"evaluator_email": (evaluator and get_email_address(evaluator)) or ""}
