"""Enrolling many people in a course."""

import frappe
from frappe import _

from lms.lms.bulk_enrollment.enroll import can_enroll_others, enroll_each, get_paid_kind, require_user
from lms.lms.bulk_enrollment.parsing import parse_members, parse_payment_args
from lms.lms.bulk_enrollment.payments import resolve_payment

# Level-1 fields on LMS Enrollment that a course author sets here: can_enroll_others above authorised them for this course, which no DocPerm role can say.
ENROLLMENT_PURCHASE_FIELDS = ("purchased_certificate", "payment")


@frappe.whitelist(methods=["POST"])
def enroll_students_in_course(
	course: str,
	members: list | str,
	purchased_certificate: bool = False,
	payment_details: dict | str | None = None,
	linked_payments: dict | str | None = None,
	member_payment_details: dict | str | None = None,
) -> dict:
	"""Enroll each member, a username or email, in the course; one who cannot be enrolled is
	reported in `errors`, except emails from a non-Moderator, which all go to `emails`. With
	`purchased_certificate`, members already enrolled are upgraded to the certificate instead.
	`member_payment_details` overrides payment values and address for named members."""
	if not isinstance(course, str) or not frappe.db.exists("LMS Course", course):
		frappe.throw(_("Invalid course."))
	if not can_enroll_others("LMS Course", course):
		frappe.throw(_("You cannot enroll students in this course."), frappe.PermissionError)
	if not isinstance(purchased_certificate, bool | int) or purchased_certificate not in (0, 1):
		frappe.throw(_("Purchased certificate must be true or false."))
	if not isinstance(members, list | str):
		frappe.throw(_("Members must be a list of users."))
	if not all(
		isinstance(arg, dict | str | None)
		for arg in (payment_details, linked_payments, member_payment_details)
	):
		frappe.throw(_("Payment arguments must be JSON objects."))

	purchased_certificate = bool(purchased_certificate)
	kind = get_paid_kind("LMS Course", course, purchased_certificate)
	if purchased_certificate and kind != "certificate":
		frappe.throw(
			_(
				"The certificate cannot be bought separately on a paid course. Turn off the certificate switch and try again."
			)
			if kind == "course"
			else _(
				"This course does not sell a paid certificate. Turn off the certificate switch and try again."
			)
		)
	has_payments = payment_details is not None or linked_payments is not None
	if has_payments:
		if kind is None:
			frappe.throw(_("Payments can only be recorded for a paid course or a purchased certificate."))

	members = parse_members(members)
	details, linked, member_details = parse_payment_args(
		payment_details, linked_payments, member_payment_details, members
	)
	for_certificate = kind == "certificate"

	def enroll_one(member: str) -> str:
		user = require_user(member)
		# Same lock order as LMSEnrollment.validate_duplicate_enrollment: course first.
		frappe.db.get_value("LMS Course", course, "name", for_update=True)
		existing = frappe.db.get_value(
			"LMS Enrollment",
			{"course": course, "member": user.name},
			["name", "purchased_certificate"],
			as_dict=True,
			for_update=purchased_certificate,
		)
		if existing and purchased_certificate and existing.purchased_certificate:
			frappe.throw(_("Certificate already purchased by {0}.").format(user.full_name))

		payment = resolve_payment(
			user, member, "LMS Course", course, for_certificate, details, linked, member_details
		)
		if has_payments and not payment:
			frappe.throw(
				_("No payment was given for {0}. Add a payment for this student.").format(user.full_name)
			)

		if existing and purchased_certificate:
			enrollment = frappe.get_doc("LMS Enrollment", existing.name)
			enrollment.purchased_certificate = 1
			if payment:
				enrollment.payment = payment
			enrollment.flags.ignore_permlevel_for_fields = ENROLLMENT_PURCHASE_FIELDS
			enrollment.save()
			return "upgraded"

		enrollment = frappe.get_doc(
			{
				"doctype": "LMS Enrollment",
				"course": course,
				"member": user.name,
				"purchased_certificate": int(purchased_certificate),
				"payment": payment,
			}
		)
		enrollment.flags.ignore_permlevel_for_fields = ENROLLMENT_PURCHASE_FIELDS
		enrollment.insert()
		return "added"

	outcomes, errors = enroll_each(members, enroll_one)
	return {
		"added": outcomes.get("added", []),
		"upgraded": outcomes.get("upgraded", []),
		"emails": outcomes.get("emails", []),
		"errors": errors,
	}
