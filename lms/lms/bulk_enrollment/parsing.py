"""Reading what the enroll dialog sends: members, payments and addresses."""

import math

import frappe
from frappe import _

MAX_BULK_ENROLL_MEMBERS: int = 50


REQUIRED_DETAIL_KEYS = {"amount", "currency"}


PAYMENT_DETAIL_KEYS = REQUIRED_DETAIL_KEYS | {"source"}


MEMBER_DETAIL_KEYS = PAYMENT_DETAIL_KEYS | {"billing_name"}


ADDRESS_KEYS = {"address_line1", "address_line2", "city", "state", "country", "pincode", "phone"}


REQUIRED_ADDRESS_KEYS = ("address_line1", "city", "country")


MAX_ADDRESS_VALUE_LENGTH = 140


# LMS Payment.amount is a decimal(21, 9) column.
MAX_AMOUNT = 10**12


def _decode(value: dict | list | str | None, label: str) -> frappe._dict | list[str]:
	if isinstance(value, str):
		try:
			return frappe.parse_json(value)
		except Exception:
			frappe.throw(_("{0} is not valid JSON. Send it as a JSON value and try again.").format(label))
	return value


def parse_members(members: list | str, limit: int | None = MAX_BULK_ENROLL_MEMBERS) -> list[str]:
	members = _decode(members, _("Members"))
	if not isinstance(members, list) or not all(isinstance(m, str) and m.strip() for m in members):
		frappe.throw(_("Members must be a list of usernames or emails. Remove empty entries and try again."))

	if not members:
		frappe.throw(_("Add at least one student to enroll."))

	seen, unique = set(), []
	for member in members:
		member = member.strip()
		if member.lower() not in seen:
			seen.add(member.lower())
			unique.append(member)

	if limit is not None and len(unique) > limit:
		frappe.throw(
			_("You can enroll at most {0} students at a time. Remove {1} and try again.").format(
				limit, len(unique) - limit
			)
		)
	return unique


def _check_amount(amount: int) -> None:
	if (
		isinstance(amount, bool)
		or not isinstance(amount, int | float)
		or not math.isfinite(amount)
		or amount < 0
	):
		frappe.throw(_("Payment amount must be a number that is zero or more."))
	if amount >= MAX_AMOUNT:
		frappe.throw(_("Payment amount must be less than {0}.").format(MAX_AMOUNT))


def _check_exists(doctype: str, value: str) -> None:
	if not isinstance(value, str) or not frappe.db.exists(doctype, value):
		frappe.throw(_("{0} {1} does not exist. Choose an existing {0}.").format(_(doctype), value))


def _field_label(key: str) -> str:
	return {
		"currency": _("Currency"),
		"source": _("Source"),
		"billing_name": _("Billing Name"),
		"address_line1": _("Address Line 1"),
		"city": _("City"),
		"country": _("Country"),
	}[key]


def _parse_address(address: object, owner: str) -> dict[str, str] | str:
	"""An Address name links that address; an object creates one, and an empty object means none."""
	if isinstance(address, str):
		name = address.strip()
		if (
			not name
			or not frappe.db.exists("Address", name)
			or not frappe.has_permission("Address", "read", doc=name)
		):
			frappe.throw(
				_("{0} names an address that does not exist. Choose an existing address.").format(owner)
			)
		return name
	if not isinstance(address, dict) or not set(address) <= ADDRESS_KEYS:
		frappe.throw(
			_("Address must be an Address name or an object with only these keys: {0}.").format(
				", ".join(sorted(ADDRESS_KEYS))
			)
		)
	if not all(isinstance(value, str) for value in address.values()):
		frappe.throw(_("Every address value must be text."))
	address = {key: value.strip() for key, value in address.items() if value.strip()}
	if any(len(value) > MAX_ADDRESS_VALUE_LENGTH for value in address.values()):
		frappe.throw(
			_("{0} has an address value longer than {1} characters.").format(owner, MAX_ADDRESS_VALUE_LENGTH)
		)
	missing = [_field_label(key) for key in REQUIRED_ADDRESS_KEYS if address and key not in address]
	if missing:
		frappe.throw(
			_("{0} is missing {1}. Fill these in, or clear the address to record none.").format(
				owner, ", ".join(missing)
			)
		)
	if "country" in address:
		_check_exists("Country", address["country"])
	return address


def parse_payment_details(details: dict | str | None) -> frappe._dict | None:
	if details is None:
		return None
	details = _decode(details, _("Payment details"))
	keys = set(details) if isinstance(details, dict) else set()
	if not isinstance(details, dict) or not REQUIRED_DETAIL_KEYS <= keys <= PAYMENT_DETAIL_KEYS | {"address"}:
		frappe.throw(_("Payment details must have amount and currency, and may add source and address."))

	_check_amount(details["amount"])
	_check_exists("Currency", details["currency"])
	source = details.get("source") or None
	if source:
		_check_exists("LMS Source", source)
	address = _parse_address(details["address"], _("The common address")) if "address" in details else {}
	return frappe._dict(
		amount=details["amount"], currency=details["currency"], source=source, address=address
	)


def parse_member_payment_details(
	details: dict | str | None, members: list[str], linked: dict[str, str] | None = None
) -> dict[str, dict]:
	if details is None:
		return {}
	details = _decode(details, _("Member payment details"))
	if not isinstance(details, dict) or not all(isinstance(m, str) for m in details):
		frappe.throw(_("Member payment details must map each member to an object."))
	if len(details) > MAX_BULK_ENROLL_MEMBERS:
		frappe.throw(
			_("Member payment details can cover at most {0} students.").format(MAX_BULK_ENROLL_MEMBERS)
		)

	known = {m.lower() for m in members}
	linked_members = {m.lower() for m in linked or {}}
	parsed = {}
	for member, values in details.items():
		if member.lower() not in known:
			frappe.throw(_("Member payment details name {0}, who is not in the members list.").format(member))
		if member.lower() in parsed:
			frappe.throw(_("Member payment details name {0} more than once.").format(member))
		if member.lower() in linked_members:
			frappe.throw(
				_("{0} has a linked payment, so their payment details cannot be changed.").format(member)
			)
		parsed[member.lower()] = _parse_member_values(member, values)
	return parsed


def _parse_member_values(member: str, values: object) -> dict:
	if not isinstance(values, dict) or not set(values) <= MEMBER_DETAIL_KEYS | {"address"}:
		frappe.throw(
			_("Payment details for {0} must be an object with only these keys: {1}.").format(
				member, ", ".join(sorted(MEMBER_DETAIL_KEYS | {"address"}))
			)
		)
	clean = {key: value for key, value in values.items() if key != "address"}
	if "amount" in clean:
		_check_amount(clean["amount"])
	if clean.get("source") is None:
		clean.pop("source", None)
	for key in ("currency", "source", "billing_name"):
		if key not in clean:
			continue
		if not isinstance(clean[key], str):
			frappe.throw(_("{0} for {1} must be text.").format(_field_label(key), member))
		if key == "source" and not clean[key].strip():
			del clean[key]
			continue
		if not clean[key].strip():
			frappe.throw(_("{0} for {1} cannot be empty.").format(_field_label(key), member))
	if "currency" in clean:
		_check_exists("Currency", clean["currency"])
	if "source" in clean:
		_check_exists("LMS Source", clean["source"])
	if "address" in values:
		clean["address"] = _parse_address(values["address"], _("The address for {0}").format(member))
	return clean


def parse_payment_args(
	payment_details: dict | str | None,
	linked_payments: dict | str | None,
	member_payment_details: dict | str | None,
	members: list[str],
) -> tuple[frappe._dict | None, dict[str, str], dict[str, dict]]:
	details = parse_payment_details(payment_details)
	linked = parse_linked_payments(linked_payments)
	if member_payment_details is not None and details is None:
		frappe.throw(_("Per-student payment details need the common payment details too."))
	return details, linked, parse_member_payment_details(member_payment_details, members, linked)


def parse_linked_payments(linked: dict | str | None) -> dict[str, str]:
	if linked is None:
		return {}
	linked = _decode(linked, _("Linked payments"))
	if not isinstance(linked, dict) or not all(
		isinstance(member, str) and isinstance(payment, str) for member, payment in linked.items()
	):
		frappe.throw(_("Linked payments must map each member to an LMS Payment name."))
	return linked
