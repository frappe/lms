# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.email.doctype.email_template.email_template import get_email_template
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.utils import get_email_address, nowdate
from pypika import Case

from lms.lms.access.authored import is_site_administrator
from lms.lms.access.course import certifies
from lms.lms.people import is_grader


class LMSCertificate(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		batch_name: DF.Link | None
		batch_title: DF.Data | None
		course: DF.Link | None
		course_title: DF.Data | None
		evaluator: DF.Link | None
		evaluator_name: DF.Data | None
		expiry_date: DF.Date | None
		issue_date: DF.Date
		member: DF.Link
		member_name: DF.Data | None
		published: DF.Check
		template: DF.Link
	# end: auto-generated types

	def validate(self):
		# Eligibility is checked when a certificate is issued or re-homed, not on
		# every edit: changing the expiry of an issued certificate must not fail
		# because the member's progress or enrolment has changed since.
		if self.is_new() or any(
			self.has_value_changed(field) for field in ("member", "course", "batch_name")
		):
			self.validate_criteria()
		self.validate_duplicate_certificate()

	def autoname(self):
		self.name = make_autoname("hash", self.doctype)

	def after_insert(self):
		self.send_certification_email()

	def send_certification_email(self):
		outgoing_email_account = frappe.get_cached_value(
			"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name"
		)
		if outgoing_email_account or frappe.conf.get("mail_login"):
			self.send_mail()

	def send_mail(self):
		subject = _("Congratulations on getting certified!")
		template = "certification"
		custom_template = frappe.db.get_single_value("LMS Settings", "certification_template")

		batch_title = (
			self.batch_title
			or (frappe.db.get_value("LMS Batch", self.batch_name, "title") if self.batch_name else "")
			or ""
		)
		course_title = frappe.db.get_value("LMS Course", self.course, "title") if self.course else ""

		args = {
			"member_name": self.member_name,
			"course_name": self.course,
			"course_title": course_title or batch_title,
			"batch_name": self.batch_name,
			"batch_title": batch_title,
			"name": self.name,
			"template": self.template,
			"doc": self,
		}

		if custom_template:
			email_template = get_email_template(custom_template, args)
			subject = email_template.get("subject")
			content = email_template.get("message")
		frappe.sendmail(
			recipients=get_email_address(self.member),
			subject=subject,
			template=template if not custom_template else None,
			content=content if custom_template else None,
			args=args,
			header=[subject, "green"],
		)

	def validate_criteria(self):
		self.validate_role_of_owner()
		if self.batch_name:
			self.validate_batch_enrollment()
		elif self.course:
			self.validate_course_enrollment()

	def validate_role_of_owner(self):
		roles = frappe.get_roles()
		is_admin = any(role in roles for role in ["Moderator", "Course Creator", "Batch Evaluator"])
		if not self.course and not self.batch_name and not is_admin:
			frappe.throw(_("Course or Batch is required to issue a certificate."))

	def validate_batch_enrollment(self):
		if self.batch_name:
			is_enrolled = frappe.db.exists(
				"LMS Batch Enrollment", {"batch": self.batch_name, "member": self.member}
			)
			if not is_enrolled:
				frappe.throw(_("Certification cannot be issued as the member is not enrolled in this batch."))

	def validate_course_enrollment(self):
		if self.course:
			is_enrolled = frappe.db.exists("LMS Enrollment", {"course": self.course, "member": self.member})
			if not is_enrolled:
				frappe.throw(
					_("Certification cannot be issued as the member is not enrolled in this course.")
				)

			# An evaluator issues an evaluated course's certificate whatever the progress.
			course = frappe.db.get_value(
				"LMS Course", self.course, ["enable_certification", "evaluation"], as_dict=True
			)
			if course.enable_certification and not course.evaluation:
				progress = frappe.db.get_value(
					"LMS Enrollment", {"course": self.course, "member": self.member}, "progress"
				)
				if progress < 100:
					frappe.throw(
						_("Certification cannot be issued as the member has not completed the course.")
					)

	def validate_duplicate_certificate(self):
		self.validate_course_duplicates()
		self.validate_batch_duplicates()

	def validate_course_duplicates(self):
		if self.course:
			course_duplicates = frappe.get_all(
				"LMS Certificate",
				filters={
					"member": self.member,
					"name": ["!=", self.name],
					"course": self.course,
					# A member may hold one certificate per batch of the same course.
					"batch_name": self.batch_name or ["is", "not set"],
				},
				fields=["name", "course", "course_title"],
			)
			if len(course_duplicates):
				full_name = frappe.db.get_value("User", self.member, "full_name")
				frappe.throw(
					_("{0} is already certified for the course {1}").format(
						full_name, course_duplicates[0].course_title
					)
				)

	def validate_batch_duplicates(self):
		# A course certificate is one per batch of that course, which the course
		# check covers; this one is for the certificate of the batch as a whole.
		if self.batch_name and not self.course:
			batch_duplicates = frappe.get_all(
				"LMS Certificate",
				filters={
					"member": self.member,
					"name": ["!=", self.name],
					"batch_name": self.batch_name,
					"course": ["is", "not set"],
				},
				fields=["name", "batch_name", "batch_title"],
			)
			if len(batch_duplicates):
				full_name = frappe.db.get_value("User", self.member, "full_name")
				frappe.throw(
					_("{0} is already certified for the batch {1}").format(
						full_name, batch_duplicates[0].batch_title
					)
				)

	def on_update(self):
		# The learner sees and prints their certificate; what it says is set by
		# whoever issued it.
		frappe.share.add_docshare(
			self.doctype,
			self.name,
			self.member,
			read=1,
			write=0,
			share=0,
			flags={"ignore_share_permission": True},
		)


def has_website_permission(doc, ptype, user, verbose=False):
	return ptype in ["read", "print"] and bool(doc.published)


def get_latest_certificate(member, course, *, for_update=False):
	"""A member can hold one certificate per batch of a course plus one
	course-level (no batch) certificate; prefer the course-level one, else
	the most recently issued."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	no_batch = Certificate.batch_name.isnull() | (Certificate.batch_name == "")
	has_batch = Case().when(no_batch, 0).else_(1)
	query = (
		frappe.qb.from_(Certificate)
		.select(Certificate.name, Certificate.template, Certificate.issue_date)
		.where(Certificate.member == member)
		.where(Certificate.course == course)
		.orderby(has_batch)
		.orderby(Certificate.issue_date, order=frappe.qb.desc)
		.orderby(Certificate.creation, order=frappe.qb.desc)
		.limit(1)
	)
	if for_update:
		query = query.for_update()
	rows = query.run(as_dict=True)
	return rows[0] if rows else None


def is_certified(course, *, for_update=False):
	certificate = get_latest_certificate(frappe.session.user, course, for_update=for_update)
	return certificate.name if certificate else None


@frappe.whitelist(methods=["POST"])
def create_certificate(course: str):
	# Serialize requests for the same course before checking for an existing certificate.
	frappe.db.get_value("LMS Course", course, "name", for_update=True)
	certificate = is_certified(course, for_update=True)
	if certificate:
		return frappe.db.get_value(
			"LMS Certificate", certificate, ["name", "course", "template"], as_dict=True
		)

	else:
		validate_certification_eligibility(course)
		default_certificate_template = get_default_certificate_template()
		certificate = frappe.get_doc(
			{
				"doctype": "LMS Certificate",
				"member": frappe.session.user,
				"course": course,
				"batch_name": get_enrollment_batch(course, frappe.session.user),
				"issue_date": nowdate(),
				"template": default_certificate_template,
			}
		)
		certificate.save(ignore_permissions=True)
		return certificate


def get_enrollment_batch(course: str, member: str) -> str | None:
	"""The batch a member took the course through, which a certificate for it names.
	None once they were removed from it: that keeps the course enrollment, which
	still names the batch, and a certificate naming it would be refused."""
	batch = frappe.db.get_value(
		"LMS Enrollment", {"course": course, "member": member}, "enrollment_from_batch"
	)
	if batch and frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member}):
		return batch
	return None


def get_default_certificate_template():
	default_certificate_template = frappe.db.get_value(
		"Property Setter",
		{
			"doc_type": "LMS Certificate",
			"property": "default_print_format",
		},
		"value",
	)
	if not default_certificate_template:
		default_certificate_template = frappe.db.get_value(
			"Print Format",
			{
				"doc_type": "LMS Certificate",
			},
		)

	return default_certificate_template


def validate_certification_eligibility(course):
	enrollment = frappe.db.get_value(
		"LMS Enrollment",
		{"course": course, "member": frappe.session.user},
		["progress", "purchased_certificate"],
		as_dict=True,
	)
	if not enrollment:
		frappe.throw(_("You are not enrolled in this course."))

	settings = frappe.db.get_value(
		"LMS Course", course, ["enable_certification", "evaluation", "paid_certificate"], as_dict=True
	)
	if not settings.enable_certification:
		frappe.throw(_("Certification is not enabled for this course."))

	if settings.evaluation:
		frappe.throw(_("An evaluator issues this certificate after your evaluation."))

	if settings.paid_certificate and not enrollment.purchased_certificate:
		frappe.throw(_("Buy the certificate before you get it."))

	if enrollment.progress < 100:
		frappe.throw(_("You have not completed the course yet."))


def has_permission(doc, ptype="read", user=None):
	user = user or frappe.session.user
	roles = frappe.get_roles(user)
	if is_site_administrator(user) or "Moderator" in roles:
		return True
	if ptype in ("read", "select", "print"):
		if "Course Creator" in roles or "Batch Evaluator" in roles:
			return True
		# A learner reads their own certificate before it is published, whoever issued it.
		return doc.member == user or bool(doc.published)
	if "Course Creator" in roles and is_course_or_batch_author(doc, ptype, user):
		return True
	return "Batch Evaluator" in roles and is_assigned_evaluator(doc, ptype, user)


def is_course_or_batch_author(doc, ptype, user):
	"""Scope comes from the stored row, as for an evaluator: the caller controls
	every in-memory field and must not re-home the certificate into a course or
	batch they author."""
	if ptype == "create":
		return authors_certificate(doc.course, doc.batch_name, user)

	stored = frappe.db.get_value("LMS Certificate", doc.name, ["course", "batch_name"], as_dict=True)
	if not stored or not authors_certificate(stored.course, stored.batch_name, user):
		return False
	if (doc.course, doc.batch_name) == (stored.course, stored.batch_name):
		return True
	return authors_certificate(doc.course, doc.batch_name, user)


def authors_certificate(course, batch_name, user):
	"""A certificate belongs to the staff of its course and, when issued from a
	batch, to that batch's staff too, but only for the batch's own courses.
	Owning the course or batch alone certifies no one."""
	if certifies("LMS Course", course, user=user):
		return True
	if course and not batch_offers_course(batch_name, course):
		return False
	return certifies("LMS Batch", batch_name, user=user)


def batch_offers_course(batch_name, course):
	return bool(
		frappe.db.exists("Batch Course", {"parent": batch_name, "parenttype": "LMS Batch", "course": course})
	)


def is_assigned_evaluator(doc, ptype, user):
	"""Scope comes from the stored row: the caller controls every in-memory field,
	`evaluator` included, and must not re-home the certificate outside their batch."""
	if ptype == "create":
		return evaluates_certificate(doc.course, doc.batch_name, doc.member, user)

	stored = frappe.db.get_value(
		"LMS Certificate", doc.name, ["evaluator", "course", "batch_name", "member"], as_dict=True
	)
	if not stored:
		return False
	if stored.evaluator != user and not evaluates_certificate(
		stored.course, stored.batch_name, stored.member, user
	):
		return False
	if (doc.course, doc.batch_name, doc.member) == (stored.course, stored.batch_name, stored.member):
		return True
	return evaluates_certificate(doc.course, doc.batch_name, doc.member, user)


def evaluates_certificate(course, batch_name, member, user):
	"""A course certificate belongs to the Graders of that course, or of the batch
	that runs it. A batch certificate (no course, issued from Generate Certificates)
	belongs to the batch's Graders, and only for a student enrolled in it."""
	if course:
		return is_grader(user, course, batch_name)
	if not batch_name:
		return False
	return bool(
		is_grader(user, None, batch_name)
		and frappe.db.exists("LMS Batch Enrollment", {"batch": batch_name, "member": member})
	)


def get_permission_query_conditions(user):
	user = user or frappe.session.user
	roles = frappe.get_roles(user)
	if "Moderator" in roles or "Course Creator" in roles or "Batch Evaluator" in roles:
		return None
	return """(`tabLMS Certificate`.published = 1)"""


def on_doctype_update():
	# Backs the locking (member, course, batch_name) read in api.save_*_details.
	frappe.db.add_index("LMS Certificate", ["member", "course", "batch_name"])
