"""Adding many people to a batch."""

import frappe
from frappe import _


@frappe.whitelist(methods=["POST"])
def add_students_to_batch(
	batch: str,
	members: list | str,
	payment_details: dict | str | None = None,
	linked_payments: dict | str | None = None,
	member_payment_details: dict | str | None = None,
) -> dict:
	"""Enroll each member, a username or email, in the batch; one who cannot be added is reported
	in `errors`, except emails from a non-Moderator, which all go to `emails`. For a paid batch,
	`payment_details` records a received payment per member, `linked_payments` attaches existing
	ones and `member_payment_details` overrides payment values for named members."""
	# Imported here: bulk_enrollment reaches this module back through lms.lms.utils.
	from lms.lms.bulk_enrollment.enroll import can_enroll_others, enroll_each, get_paid_kind, require_user
	from lms.lms.bulk_enrollment.parsing import parse_members, parse_payment_args
	from lms.lms.bulk_enrollment.payments import resolve_payment

	if not isinstance(batch, str) or not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("Invalid batch."))
	if not isinstance(members, list | str):
		frappe.throw(_("Members must be a list of users."))
	if not all(
		isinstance(arg, dict | str | None)
		for arg in (payment_details, linked_payments, member_payment_details)
	):
		frappe.throw(_("Payment arguments must be JSON objects."))

	has_payments = payment_details is not None or linked_payments is not None
	if has_payments:
		if not can_enroll_others("LMS Batch", batch):
			frappe.throw(_("You cannot record payments for this batch."), frappe.PermissionError)
		if get_paid_kind("LMS Batch", batch) != "batch":
			frappe.throw(_("Payments can only be recorded for a paid batch."))

	members = parse_members(members) if has_payments else parse_members(members, limit=None)
	details, linked, member_details = parse_payment_args(
		payment_details, linked_payments, member_payment_details, members
	)

	def enroll_one(member: str) -> str:
		user = require_user(member)
		payment = resolve_payment(user, member, "LMS Batch", batch, False, details, linked, member_details)
		if has_payments and not payment:
			frappe.throw(
				_("No payment was given for {0}. Add a payment for this student.").format(user.full_name)
			)
		frappe.get_doc(
			{"doctype": "LMS Batch Enrollment", "batch": batch, "member": user.name, "payment": payment}
		).insert()
		return "added"

	outcomes, errors = enroll_each(members, enroll_one)
	return {"added": outcomes.get("added", []), "emails": outcomes.get("emails", []), "errors": errors}
