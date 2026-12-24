"""Asking Razorpay whether a payment really arrived."""

import time
from collections.abc import Callable
from typing import Any

import frappe
import requests
from frappe.utils import cint, flt

from lms.lms.payments.records import get_payment_total, refuse_payment


def verify_razorpay_payment(data: dict, payment: dict) -> bool:
	payment_id = data.get("razorpay_payment_id")
	if not payment_id or not isinstance(payment_id, str):
		return refuse_payment(data, "The callback carries no Razorpay payment id.")

	try:
		client = get_razorpay_client()
		gateway_payment = frappe._dict(fetch_from_razorpay(client.payment.fetch, payment_id))
		order = None
		if gateway_payment.order_id:
			order = frappe._dict(fetch_from_razorpay(client.order.fetch, gateway_payment.order_id))
	except RazorpayUnavailableError:
		raise
	except Exception:
		return refuse_payment(data, f"Razorpay lookup failed:\n{frappe.get_traceback()}")

	mismatch = get_razorpay_mismatch(gateway_payment, order, payment)
	if mismatch:
		return refuse_payment(data, mismatch)

	data.order_id = order.id
	return True


RAZORPAY_LOOKUP_ATTEMPTS = 3


class RazorpayUnavailableError(Exception):
	pass


def fetch_from_razorpay(fetch: Callable, record_id: str) -> dict:
	"""Retry the lookup while Razorpay is unreachable or failing on its side, so a
	paid checkout is not refused over a blip. An unknown id is refused at once."""
	from razorpay.errors import GatewayError, ServerError

	for attempt in range(RAZORPAY_LOOKUP_ATTEMPTS):
		try:
			return fetch(record_id)
		except (GatewayError, ServerError, requests.ConnectionError, requests.Timeout) as e:
			if attempt == RAZORPAY_LOOKUP_ATTEMPTS - 1:
				raise RazorpayUnavailableError(str(e)) from e
			time.sleep(attempt + 1)


def get_razorpay_client() -> Any:
	from payments.utils import get_payment_gateway_controller

	controller = get_payment_gateway_controller("Razorpay")
	controller.init_client()
	return controller.client


def get_razorpay_mismatch(gateway_payment: dict, order: dict | None, payment: dict) -> str | None:
	if gateway_payment.status not in ("authorized", "captured"):
		return f"Razorpay payment status is {gateway_payment.status}."

	if not order or order.receipt != payment.name:
		return f"Razorpay order {gateway_payment.order_id} was not created for LMS Payment {payment.name}."

	if (gateway_payment.currency or "").upper() != (payment.currency or "").upper():
		return f"Razorpay payment currency {gateway_payment.currency} does not match {payment.currency}."

	expected = flt(get_payment_total(payment)) * 100
	if abs(cint(gateway_payment.amount) - expected) >= 1:
		return f"Razorpay payment amount {gateway_payment.amount} does not match {expected}."
