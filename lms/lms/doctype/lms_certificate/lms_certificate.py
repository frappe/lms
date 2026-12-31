# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.email.doctype.email_template.email_template import get_email_template
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.query_builder import Bracket
from frappe.utils import get_email_address
from jinja2 import TemplateError
from pypika.terms import Criterion, Field, LiteralValue, Tuple

from lms.lms.access.authored import role_parents
from lms.lms.access.course import (
	batch_offers_course,
	certifies,
	render_condition,
)
from lms.lms.certificates.issuing import has_completed
from lms.lms.locking import locked_count
from lms.lms.people import EDITOR, GRADER, can_grade, is_grader
from lms.lms.roles import STAFF_ROLES, Member, Role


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

	def validate(self) -> None:
		# Eligibility is checked when a certificate is issued or re-homed, not on
		# every edit: changing the expiry of an issued certificate must not fail
		# because the member's progress or enrolment has changed since.
		if self.is_new() or any(
			self.has_value_changed(field) for field in ("member", "course", "batch_name")
		):
			self.validate_criteria()
		self.validate_evaluator()
		self.validate_duplicate_certificate()

	def validate_evaluator(self) -> None:
		if self.flags.evaluator_from_evaluation:
			return
		if self.is_new() and not self.evaluator and can_grade():
			self.evaluator = frappe.session.user
		if not self.evaluator or not (self.is_new() or self.has_value_changed("evaluator")):
			return
		if not can_grade(self.evaluator):
			frappe.throw(_("{0} is not an evaluator.").format(frappe.bold(self.evaluator)))

	def autoname(self) -> None:
		self.name = make_autoname("hash", self.doctype)

	def after_insert(self) -> None:
		self.validate_against_committed_rows()
		self.send_certification_email_or_log()

	def validate_against_committed_rows(self) -> None:
		"""validate_duplicate_certificate reads this request's snapshot, which misses a
		certificate another request committed meanwhile."""
		key = {
			"member": self.member,
			"course": self.course or ("is", "not set"),
			"batch_name": self.batch_name or ("is", "not set"),
		}
		if (self.course or self.batch_name) and locked_count("LMS Certificate", key) > 1:
			frappe.throw(_("{0} already has this certificate.").format(self.member_name))

	def send_certification_email_or_log(self) -> None:
		"""A failed email, such as a broken template, must not stop the certificate."""
		messages = len(frappe.local.message_log)
		frappe.db.savepoint("certification_email")
		try:
			self.send_certification_email()
		except (frappe.ValidationError, TemplateError):
			frappe.db.rollback(save_point="certification_email")
			del frappe.local.message_log[messages:]
			frappe.log_error(
				title="Certification email failed", reference_doctype=self.doctype, reference_name=self.name
			)
		else:
			frappe.db.release_savepoint("certification_email")

	def send_certification_email(self) -> None:
		outgoing_email_account = frappe.get_cached_value(
			"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name"
		)
		if outgoing_email_account or frappe.conf.get("mail_login"):
			self.send_mail()

	def send_mail(self) -> None:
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

	def validate_criteria(self) -> None:
		self.validate_role_of_owner()
		self.validate_not_own()
		if self.batch_name:
			self.validate_batch_enrollment()
		elif self.course:
			self.validate_course_enrollment()
			self.validate_completion()
		self.validate_evaluation()

	def validate_role_of_owner(self) -> None:
		if not self.course and not self.batch_name and not Member().has_role(*STAFF_ROLES):
			frappe.throw(_("Course or Batch is required to issue a certificate."))

	def validate_not_own(self) -> None:
		"""Learners claim only the certificate of completing a course; any other needs someone else."""
		if self.member != frappe.session.user:
			return
		by_completion = self.course and not frappe.db.get_value("LMS Course", self.course, "evaluation")
		if not (by_completion and has_completed(self.course, self.member)):
			frappe.throw(_("You cannot issue your own certificate."), frappe.PermissionError)

	def validate_batch_enrollment(self) -> None:
		if not frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch_name, "member": self.member}):
			frappe.throw(_("Certification cannot be issued as the member is not enrolled in this batch."))

	def validate_course_enrollment(self) -> None:
		if not frappe.db.exists("LMS Enrollment", {"course": self.course, "member": self.member}):
			frappe.throw(_("Certification cannot be issued as the member is not enrolled in this course."))

	def validate_completion(self) -> None:
		# An evaluator issues an evaluated course's certificate whatever the progress.
		course = frappe.db.get_value(
			"LMS Course", self.course, ["enable_certification", "evaluation"], as_dict=True
		)
		if (
			course.enable_certification
			and not course.evaluation
			and not has_completed(self.course, self.member)
		):
			frappe.throw(_("Certification cannot be issued as the member has not completed the course."))

	def validate_evaluation(self) -> None:
		"""An evaluated course's certificate needs a passed evaluation, whoever issues it."""
		if not (self.course and frappe.db.get_value("LMS Course", self.course, "evaluation")):
			return
		key = {
			"member": self.member,
			"course": self.course,
			"batch_name": self.batch_name or ("is", "not set"),
		}
		if not get_passed_evaluation(key):
			frappe.throw(_("Issue a certificate once the evaluation has passed."))

	def validate_duplicate_certificate(self) -> None:
		self.validate_course_duplicates()
		self.validate_batch_duplicates()

	def validate_course_duplicates(self) -> None:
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

	def validate_batch_duplicates(self) -> None:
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


# email-ids: the learner's certificate may be shared with them again once `owner` and
# `modified_by` are not emails; until then they read it through LMS and print it here.
def has_website_permission(doc: Document, ptype: str, user: str, verbose: bool = False) -> bool:
	"""Anyone prints a published certificate; its learner prints it before that too."""
	return ptype in ["read", "print"] and (bool(doc.published) or doc.member == user)


def get_passed_evaluation(key: dict) -> frappe._dict | None:
	"""The latest evaluation decides: a retake that failed withdraws an earlier pass."""
	evaluation = frappe.db.get_value(
		"LMS Certificate Evaluation", key, ["evaluator", "status"], as_dict=True, order_by="creation desc"
	)
	return evaluation if evaluation and evaluation.status == "Pass" else None


def has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
	"""Published certificates are public. An unpublished one is its member's, its
	evaluator's and its course or batch authors'."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True
	if ptype in ("read", "select", "print"):
		# A learner reads their own certificate before it is published, whoever issued it.
		if doc.member == user or doc.published:
			return True
		if certifies_course_or_its_batch(doc.course, doc.batch_name, user=user):
			return True
		return is_assigned_evaluator(doc, user)
	# A course's staff file nothing under a batch that does not offer it. An issued row stays
	# theirs when the batch drops the course.
	if doc.is_new() and doc.course and doc.batch_name and not batch_offers_course(doc.batch_name, doc.course):
		return False
	roles = frappe.get_roles(user)
	# member, course and batch_name are set_only_once, so a save cannot re-home the row.
	if Role.INSTRUCTOR in roles and certifies_course_or_its_batch(doc.course, doc.batch_name, user=user):
		return True
	return Role.EVALUATOR in roles and is_assigned_evaluator(doc, user)


def certifies_course_or_its_batch(course: str, batch_name: str | None, user: str) -> bool:
	"""The staff of the course and, for a batch's own courses, of the batch.
	Owning the course or batch alone certifies no one."""
	if certifies("LMS Course", course, user=user):
		return True
	if course and not batch_offers_course(batch_name, course):
		return False
	return certifies("LMS Batch", batch_name, user=user)


def is_assigned_evaluator(doc: LMSCertificate, user: str) -> bool:
	"""The evaluator of the row's course or batch now. The stored `evaluator` is a label:
	it outlives a reassignment, and a batch's staff pick it."""
	return evaluates_certificate(doc.course, doc.batch_name, doc.member, user)


def evaluates_certificate(course: str | None, batch_name: str | None, member: str, user: str) -> bool:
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


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`, as SQL. A published certificate is
	read by name, not listed: only staff hold read, and the list would name every certified
	learner's user ID."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""

	certificate = frappe.qb.DocType("LMS Certificate")
	member = LiteralValue(frappe.db.escape(user))
	batch_course = frappe.qb.DocType("Batch Course")
	offered = (
		frappe.qb.from_(batch_course)
		.select(batch_course.parent, batch_course.course)
		.where(batch_course.parenttype == "LMS Batch")
	)
	no_course = certificate.course.isnull() | (certificate.course == "")
	in_batch = no_course | Tuple(certificate.batch_name, certificate.course).isin(offered)
	condition = Bracket(
		(certificate.member == member)
		| certified_condition("LMS Course", certificate.course, user)
		| (certified_condition("LMS Batch", certificate.batch_name, user) & in_batch)
	)
	return render_condition(condition)


def certified_condition(doctype: str, parent: Field, user: str) -> Criterion:
	"""qb counterpart of `certifies`."""
	return parent.isin(role_parents(doctype, EDITOR, user)) | parent.isin(role_parents(doctype, GRADER, user))


def on_doctype_update() -> None:
	# Backs the locking (member, course, batch_name) read in issue_certificate.
	frappe.db.add_index("LMS Certificate", ["member", "course", "batch_name"])
