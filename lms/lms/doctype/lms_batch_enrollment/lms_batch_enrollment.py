# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.email.doctype.email_template.email_template import get_email_template
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import get_email_address
from pypika.terms import LiteralValue

from lms.lms.access.batch import authored_batch_condition, can_author_batch
from lms.lms.access.course import render_condition
from lms.lms.doctype.lms_batch.lms_batch import is_enrollment_open
from lms.lms.doctype.lms_enrollment.lms_enrollment import (
	AlreadyEnrolledError,
	save_unless_enrolled,
)
from lms.lms.locking import locked_count
from lms.lms.roles import Member
from lms.lms.student_view import STAFF_MEMBER_TYPE, batch_learners


class LMSBatchEnrollment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		batch: DF.Link
		confirmation_email_sent: DF.Check
		member: DF.Link
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
		member_type: DF.Literal["", "Staff"]
		member_username: DF.Data | None
		payment: DF.Link | None
		source: DF.Link | None
	# end: auto-generated types

	def after_insert(self):
		self.validate_against_committed_rows()
		# An instructor walking through their own batch needs no welcome or invites.
		if self.flags.student_view:
			return
		self.send_confirmation_email_or_log()
		from lms.lms.live_classes.invites import add_learner_to_live_classes

		add_learner_to_live_classes(self.batch)

	def send_confirmation_email_or_log(self):
		"""A failed email must not roll back the enrolment; the flag stays 0 for a resend.
		Anything the attempt wrote or said is undone with it. Any exception, since
		rendering a template can raise anything."""
		messages = len(frappe.local.message_log)
		frappe.db.savepoint("confirmation_email")
		try:
			# The enrolment itself is authorised, and a paid one is often saved from a
			# Guest payment callback, so this skips the resend endpoint's session check.
			queue_confirmation_email(self)
		except Exception:
			frappe.db.rollback(save_point="confirmation_email")
			del frappe.local.message_log[messages:]
			frappe.log_error(
				title="Batch enrollment confirmation email failed",
				reference_doctype=self.doctype,
				reference_name=self.name,
			)
		else:
			frappe.db.release_savepoint("confirmation_email")

	def validate(self):
		self.validate_owner()
		self.validate_member_type()
		self.validate_duplicate_members()
		self.validate_payment()
		self.validate_self_enrollment()
		self.validate_enrollment_window()
		self.validate_course_enrollment()

	def validate_owner(self):
		if self.flags.via_payment and self.is_new():
			# A verified payment enrolls the member who paid, as if they had enrolled
			# themselves, whoever's session (often Guest) carried the callback.
			self.owner = self.member
		if self.owner == self.member:
			return

		if can_author_batch(self.batch):
			return

		frappe.throw(_("You must be a Moderator, or this batch's instructor or evaluator, to enroll users."))

	def validate_member_type(self):
		"""A Staff row takes no seat, so only the batch's own staff may hold one."""
		if self.member_type == STAFF_MEMBER_TYPE and not can_author_batch(self.batch, user=self.member):
			frappe.throw(_("Only this batch's staff can hold a staff enrollment."), frappe.PermissionError)

	def validate_payment(self):
		paid_batch = frappe.db.get_value("LMS Batch", self.batch, "paid_batch")
		if paid_batch and not self.can_skip_payment():
			payment = frappe.db.exists(
				"LMS Payment",
				{
					"payment_for_document_type": "LMS Batch",
					"payment_for_document": self.batch,
					"member": self.member,
					"payment_received": True,
				},
			)
			if not payment:
				frappe.throw(_("Payment is required to enroll in this batch."))
			else:
				self.payment = payment

	def validate_self_enrollment(self):
		batch_details = frappe.db.get_value(
			"LMS Batch", self.batch, ["allow_self_enrollment", "paid_batch"], as_dict=True
		)
		if batch_details.paid_batch or batch_details.allow_self_enrollment:
			return
		# Enrolling someone else was already authorised by validate_owner.
		if self.owner != self.member or can_author_batch(self.batch):
			return
		frappe.throw(_("Enrollment in this batch is restricted. Please contact the Administrator."))

	def validate_enrollment_window(self):
		"""A learner enrolls themselves only in a published batch, until its enrolment close
		date. Staff enrolling someone, student view and a verified payment are not held to
		it: the payment was checked against the window before it was taken."""
		if not self.is_new() or self.owner != self.member or self.flags.via_payment:
			return
		if self.flags.student_view or can_author_batch(self.batch):
			return
		if not frappe.db.get_value("LMS Batch", self.batch, "published"):
			frappe.throw(_("This batch is not open for enrollment."))
		if not is_enrollment_open(self.batch):
			frappe.throw(_("Enrollment for this batch is closed."))

	def can_skip_payment(self):
		"""Only a site admin or Moderator enrolls themselves without paying. The
		batch's tagged instructors and evaluators may also enroll others free, and
		themselves through student view."""
		if self.flags.student_view:
			return can_author_batch(self.batch)
		if self.owner != self.member:
			return can_author_batch(self.batch)
		return Member().is_moderator

	def validate_duplicate_members(self):
		# Enrolments into one batch run one after the other from here. The check below
		# reads this request's snapshot and can miss a row committed while it waited;
		# validate_against_committed_rows catches that.
		frappe.db.get_value("LMS Batch", self.batch, "name", for_update=True)

		if frappe.db.exists("LMS Batch Enrollment", {**self.duplicate_filters(), "name": ["!=", self.name]}):
			self.throw_duplicate()

	def validate_against_committed_rows(self):
		"""validate() reads this request's snapshot, which misses an enrolment that another
		request committed while this one waited on the batch lock. Recount, now that this
		row is in, with a read that sees it."""
		if locked_count("LMS Batch Enrollment", self.duplicate_filters()) > 1:
			self.throw_duplicate()

		if self.member_type == STAFF_MEMBER_TYPE:
			return
		seat_count = frappe.db.get_value("LMS Batch", self.batch, "seat_count")
		if seat_count and locked_count("LMS Batch Enrollment", batch_learners(self.batch)) > seat_count:
			frappe.throw(_("There are no seats available in this batch."))

	def duplicate_filters(self):
		return {"batch": self.batch, "member": self.member}

	def throw_duplicate(self):
		frappe.throw(_("Member already enrolled in this batch"), AlreadyEnrolledError)

	def validate_course_enrollment(self):
		# Sorted, so two batches that share courses lock them in the same order.
		courses = frappe.get_all(
			"Batch Course", filters={"parent": self.batch}, fields=["course"], order_by="course asc"
		)

		for course in courses:
			# Same reasoning as validate_duplicate_members, one level down: without
			# the lock, two batches sharing a course can both read "absent" for the
			# same member and the loser's inner insert throws, failing an enrolment
			# that should have skipped. Batch row first, then course row, in that
			# order everywhere, and the courses in name order, so no cycle.
			frappe.db.get_value("LMS Course", course.course, "name", for_update=True)

			if not frappe.db.exists(
				"LMS Enrollment",
				{"course": course.course, "member": self.member},
			):
				enrollment = frappe.new_doc("LMS Enrollment")
				enrollment.course = course.course
				enrollment.member = self.member
				enrollment.enrollment_from_batch = self.batch
				if self.flags.student_view:
					enrollment.member_type = STAFF_MEMBER_TYPE
				# Adding the learner to the batch is what was authorised and paid for;
				# its courses come with it, whoever added them.
				enrollment.flags.via_batch_enrollment = True
				# nosemgrep: lms-unjustified-ignore-permissions - the batch enrolment saving this was already authorised; the course enrolment is part of it
				save_unless_enrolled(enrollment, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def enroll_in_batch(batch: str) -> None:
	"""Enroll the caller in `batch`, and so in its courses. Enrolling twice is a no-op."""
	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("The specified batch does not exist."))
	enrollment = frappe.new_doc("LMS Batch Enrollment", batch=batch, member=frappe.session.user)
	# nosemgrep: lms-unjustified-ignore-permissions - learners hold no DocPerm here; validate checks publishing, the window, seats and payment
	save_unless_enrolled(enrollment, ignore_permissions=True)


def enroll_paid_member(batch: str, member: str, payment: str) -> None:
	"""Enroll the member a verified payment is for, whoever's session the callback
	arrived in; see validate_owner."""
	enrollment = frappe.new_doc("LMS Batch Enrollment", batch=batch, member=member, payment=payment)
	enrollment.source = frappe.db.get_value("LMS Payment", payment, "source")
	enrollment.flags.via_payment = True
	# nosemgrep: lms-unjustified-ignore-permissions - the gateway verified this member's payment for this batch
	save_unless_enrolled(enrollment, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def send_confirmation_email(doc: Document | str) -> None:
	"""Send an enrollment's confirmation mail once, from its Desk button."""
	if isinstance(doc, str):
		name = frappe.parse_json(doc).get("name")
		doc = frappe.get_doc("LMS Batch Enrollment", name)

	is_admin = can_author_batch(doc.batch)
	is_member = doc.member == frappe.session.user

	if not is_member and not is_admin:
		frappe.throw(
			_("You do not have permission to send confirmation emails for this enrollment."),
			frappe.PermissionError,
		)

	queue_confirmation_email(doc)


def queue_confirmation_email(doc: Document):
	if not doc.confirmation_email_sent:
		outgoing_email_account = frappe.get_cached_value(
			"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name"
		)
		if not doc.confirmation_email_sent and (outgoing_email_account or frappe.conf.get("mail_login")):
			send_mail(doc)
			frappe.db.set_value(doc.doctype, doc.name, "confirmation_email_sent", 1)


def send_mail(doc):
	batch = frappe.db.get_value(
		"LMS Batch",
		doc.batch,
		[
			"name",
			"title",
			"start_date",
			"start_time",
			"medium",
			"confirmation_email_template",
		],
		as_dict=1,
	)

	subject = _("Enrollment Confirmation for {0}").format(batch.title)
	template = "batch_confirmation"
	custom_template = batch.confirmation_email_template or frappe.db.get_single_value(
		"LMS Settings", "batch_confirmation_template"
	)

	args = {
		"title": batch.title,
		"student_name": doc.member_name,
		"start_time": batch.start_time,
		"start_date": batch.start_date,
		"medium": batch.medium,
		"name": batch.name,
	}

	if custom_template:
		email_template = get_email_template(custom_template, args)
		subject = email_template.get("subject")
		content = email_template.get("message")

	frappe.sendmail(
		recipients=get_email_address(doc.member),
		subject=subject,
		template=template if not custom_template else None,
		content=content if custom_template else None,
		args=args,
		header=[_(batch.title), "green"],
		retry=3,
	)


def has_permission(doc, ptype="read", user=None):
	"""Staff DocPerm rows narrowed to the batches the user instructs or evaluates;
	an enrolled member reads their own row either way."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True

	# Self-enrollment needs no batch authorship (validate() decides whether this
	# batch allows it); a saved row is the learner's to read, not to change.
	if doc.get("member") == user and (doc.is_new() or ptype in ("read", "select", "print")):
		return True
	# batch and member are set_only_once, so a save cannot move the row.
	return can_author_batch(doc.get("batch"), user=user)


def get_permission_query_conditions(user=None):
	"""List-read counterpart of :func:`has_permission`, as SQL."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""

	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	member = LiteralValue(frappe.db.escape(user))
	condition = Bracket((enrollment.member == member) | authored_batch_condition(enrollment.batch, user))
	return render_condition(condition)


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
