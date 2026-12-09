# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import json
from typing import TypedDict

import frappe
from frappe import _
from frappe.email.doctype.email_template.email_template import get_email_template
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.query_builder import Bracket
from frappe.query_builder import functions as fn
from frappe.utils import cint, cstr, flt, get_email_address, nowdate
from pypika import Case
from pypika.terms import LiteralValue

from lms.lms.access.authored import role_parents
from lms.lms.access.course import (
	batch_offers_course,
	can_author_course,
	certifies,
	course_or_batch_author_condition,
	render_condition,
)
from lms.lms.doctype.lms_batch.lms_batch import get_batch_members
from lms.lms.people import GRADER, can_grade, get_active_graders, is_grader
from lms.lms.roles import STAFF_ROLES, Member, Role
from lms.lms.utils import get_evaluator_by_username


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
		self.validate_evaluator()
		self.validate_duplicate_certificate()

	def validate_evaluator(self):
		if self.flags.evaluator_from_evaluation:
			return
		if not self.evaluator or not (self.is_new() or self.has_value_changed("evaluator")):
			return
		if not can_grade(self.evaluator):
			frappe.throw(_("{0} is not an evaluator.").format(frappe.bold(self.evaluator)))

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
			self.validate_completion()

	def validate_role_of_owner(self):
		if not self.course and not self.batch_name and not Member().has_role(*STAFF_ROLES):
			frappe.throw(_("Course or Batch is required to issue a certificate."))

	def validate_batch_enrollment(self):
		if not frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch_name, "member": self.member}):
			frappe.throw(_("Certification cannot be issued as the member is not enrolled in this batch."))

	def validate_course_enrollment(self):
		if not frappe.db.exists("LMS Enrollment", {"course": self.course, "member": self.member}):
			frappe.throw(_("Certification cannot be issued as the member is not enrolled in this course."))

	def validate_completion(self):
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


def has_completed(course: str, member: str) -> bool:
	"""Whether `member` finished `course`, by their enrollment's progress: the one
	definition of completion every certificate path shares."""
	return flt(frappe.db.get_value("LMS Enrollment", {"course": course, "member": member}, "progress")) >= 100


# email-ids: the learner's certificate may be shared with them again once `owner` and
# `modified_by` are not emails; until then they read it through LMS and print it here.
def has_website_permission(doc, ptype, user, verbose=False):
	"""Anyone prints a published certificate; its learner prints it before that too."""
	return ptype in ["read", "print"] and (bool(doc.published) or doc.member == user)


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


class ClaimedCertificate(TypedDict):
	name: str
	course: str
	template: str


@frappe.whitelist(methods=["POST"])
def create_certificate(course: str) -> ClaimedCertificate:
	"""Claim the caller's completion certificate for a course they finished."""
	member = frappe.session.user
	# Serialize claims for the course before checking for an existing certificate.
	frappe.db.get_value("LMS Course", course, "name", for_update=True)
	existing = get_latest_certificate(member, course, for_update=True)
	if not existing:
		validate_claim(course, member)
	certificate = existing.name if existing else issue_completion_certificate(course, member).name
	return frappe.db.get_value("LMS Certificate", certificate, ["name", "course", "template"], as_dict=True)


def validate_claim(course: str, member: str) -> None:
	"""An evaluated course's certificate comes from its evaluator; a paid one, once bought."""
	settings = frappe.db.get_value("LMS Course", course, ["evaluation", "paid_certificate"], as_dict=True)
	if settings and settings.evaluation:
		frappe.throw(_("An evaluator issues this certificate after your evaluation."))
	purchased = frappe.db.get_value(
		"LMS Enrollment", {"course": course, "member": member}, "purchased_certificate"
	)
	if settings and settings.paid_certificate and not cint(purchased):
		frappe.throw(_("Buy the certificate before you get it."))


def issue_completion_certificate(course: str, member: str) -> "LMSCertificate":
	"""Issue `member`'s completion certificate. The caller decides who may ask, locks the
	course row and checks for an existing one."""
	if not frappe.db.get_value("LMS Course", course, "enable_certification"):
		frappe.throw(_("Certification is not enabled for this course."), title=_("Not certifiable"))
	if not has_completed(course, member):
		frappe.throw(_("The course is not completed yet."), title=_("Not finished"))
	certificate = frappe.get_doc(
		{
			"doctype": "LMS Certificate",
			"member": member,
			"course": course,
			"batch_name": get_enrollment_batch(course, member),
			"issue_date": nowdate(),
			"template": get_default_certificate_template(),
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - learners hold no create DocPerm; validate checks the member finished the course
	certificate.insert(ignore_permissions=True)
	return certificate


@frappe.whitelist(methods=["POST"])
def issue_certificate(
	request: str,
	issue_date: str,
	template: str,
	expiry_date: str | None = None,
	published: bool = True,
) -> str:
	"""Issue, or update, the certificate of a request whose evaluation passed. The
	course or batch evaluator or a Moderator may call. Returns the certificate's name."""
	booking = frappe.get_doc("LMS Certificate Request", request)
	member, course, batch = booking.member, booking.course, booking.batch_name or None
	if not Member().is_moderator and not evaluates_certificate(course, batch, member, frappe.session.user):
		frappe.throw(
			_("You are not the assigned evaluator for this course and batch."), frappe.PermissionError
		)
	key = {"member": member, "course": course, "batch_name": batch or ("is", "not set")}
	evaluation = frappe.db.get_value(
		"LMS Certificate Evaluation",
		{**key, "status": "Pass"},
		["name", "evaluator"],
		as_dict=True,
		order_by="creation desc",
	)
	if not evaluation:
		frappe.throw(_("Issue a certificate once the evaluation has passed."))

	frappe.db.get_value("User", member, "name", for_update=True)
	name = frappe.db.get_value("LMS Certificate", key, "name", for_update=True)
	doc = (
		frappe.get_doc("LMS Certificate", name, for_update=True)
		if name
		else frappe.get_doc(
			{
				"doctype": "LMS Certificate",
				"member": member,
				"course": course,
				"batch_name": batch,
			}
		)
	)
	doc.update(
		{
			"published": published,
			"issue_date": issue_date,
			"expiry_date": expiry_date,
			"template": template,
			# Who passed the learner, not whoever the course lists first.
			"evaluator": evaluation.evaluator,
		}
	)
	# They could grade when they passed the learner; they may since have lost the role.
	doc.flags.evaluator_from_evaluation = True
	doc.save()
	return doc.name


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


@frappe.whitelist(methods=["GET"])
def get_default_template() -> str | None:
	"""The default certificate print format, for the staff who issue certificates and may
	not read Property Setter."""
	frappe.only_for(STAFF_ROLES)
	return get_default_certificate_template()


MAX_PARTICIPANTS_PAGE = 100


class CertifiedParticipant(TypedDict):
	full_name: str
	user_image: str | None
	username: str
	headline: str | None
	open_to: str | None
	issue_date: str
	certificate_count: int


class CertificationCategory(TypedDict):
	label: str
	value: str


# POST too: frappe-ui list resources and call() post.
@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_certified_participants(
	filters: dict | None = None, start: int = 0, limit_page_length: int = 40
) -> list[CertifiedParticipant]:
	"""Holders of published certificates, latest first, at most 100 a page. Any signed-in user may call."""
	page_length = min(max(cint(limit_page_length), 1), MAX_PARTICIPANTS_PAGE)
	Certificate = frappe.qb.DocType("LMS Certificate")
	User = frappe.qb.DocType("User")
	query = (
		get_certification_query(filters)
		.select(
			User.full_name,
			User.user_image,
			User.username,
			User.headline,
			User.open_to,
			fn.Count(Certificate.name).as_("certificate_count"),
		)
		.groupby(User.full_name, User.user_image, User.username, User.headline, User.open_to)
		# Many members share an issue date; the username tie-break keeps each page the same on every load.
		.orderby("issue_date", order=frappe.qb.desc)
		.orderby(User.username)
		.offset(cint(start))
		.limit(page_length)
	)
	return query.run(as_dict=True)


# POST too: frappe-ui list resources and call() post.
@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_count_of_certified_members(filters: dict | None = None) -> int:
	"""How many people hold a published certificate matching `filters`."""
	return len(get_certification_query(filters).run())


def get_certification_query(filters: dict | None = None):
	"""One row per enabled holder of published certificates, under live course and batch titles."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	User = frappe.qb.DocType("User")
	Course = frappe.qb.DocType("LMS Course")
	Batch = frappe.qb.DocType("LMS Batch")
	query = (
		frappe.qb.from_(Certificate)
		.join(User)
		.on(Certificate.member == User.name)
		.left_join(Course)
		.on(Certificate.course == Course.name)
		.left_join(Batch)
		.on(Certificate.batch_name == Batch.name)
		.select(fn.Max(Certificate.issue_date).as_("issue_date"))
		.where(Certificate.published == 1)
		.where(User.enabled == 1)
		.groupby(Certificate.member)
	)
	filters = filters or {}
	if filters.get("category"):
		pattern = f"%{cstr(filters['category'])}%"
		query = query.where(Course.title.like(pattern) | Batch.title.like(pattern))
	if filters.get("member_name"):
		value = filters["member_name"]
		# The SPA sends ["like", "%text%"]; anything else is matched as a substring.
		is_like = isinstance(value, list | tuple) and len(value) > 1 and isinstance(value[1], str)
		query = query.where(User.full_name.like(value[1] if is_like else f"%{cstr(value)}%"))
	if filters.get("open_to_work"):
		query = query.where(User.open_to == "Work")
	if filters.get("hiring"):
		query = query.where(User.open_to == "Hiring")
	return query


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_certification_categories() -> list[CertificationCategory]:
	"""The live titles of the courses and batches published certificates are for."""
	Certificate = frappe.qb.DocType("LMS Certificate")
	Course = frappe.qb.DocType("LMS Course")
	Batch = frappe.qb.DocType("LMS Batch")
	titles = (
		frappe.qb.from_(Certificate)
		.left_join(Course)
		.on(Certificate.course == Course.name)
		.left_join(Batch)
		.on(Certificate.batch_name == Batch.name)
		.select(fn.Coalesce(Course.title, Batch.title))
		.distinct()
		.where(Certificate.published == 1)
	).run(pluck=True)
	return [{"label": title, "value": title} for title in sorted(title for title in titles if title)]


def has_permission(doc, ptype="read", user=None):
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
	roles = frappe.get_roles(user)
	# member, course and batch_name are set_only_once, so a save cannot re-home the row.
	if "LMS Instructor" in roles and certifies_course_or_its_batch(doc.course, doc.batch_name, user=user):
		return True
	return Role.EVALUATOR in roles and is_assigned_evaluator(doc, user)


def certifies_course_or_its_batch(course, batch_name, user) -> bool:
	"""The staff of the course and, for a batch's own courses, of the batch.
	Owning the course or batch alone certifies no one."""
	if certifies("LMS Course", course, user=user):
		return True
	if course and not batch_offers_course(batch_name, course):
		return False
	return certifies("LMS Batch", batch_name, user=user)


def is_assigned_evaluator(doc, user):
	"""The evaluator of the row's course or batch now. The stored `evaluator` is a label:
	it outlives a reassignment, and a batch's staff pick it."""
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


def get_permission_query_conditions(user=None):
	"""List-read counterpart of :func:`has_permission`, as SQL. A published certificate is
	read by name, not listed: only staff hold read, and the list would name every certified
	learner's user ID."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""

	certificate = frappe.qb.DocType("LMS Certificate")
	member = LiteralValue(frappe.db.escape(user))
	# evaluates_certificate's course Graders; a batch's Graders are its authors.
	evaluated_courses = role_parents("LMS Course", GRADER, user)
	no_batch = certificate.batch_name.isnull() | (certificate.batch_name == "")
	condition = Bracket(
		(certificate.member == member)
		| course_or_batch_author_condition(certificate, user)
		| (no_batch & certificate.course.isin(evaluated_courses))
	)
	return render_condition(condition)


def on_doctype_update():
	# Backs the locking (member, course, batch_name) read in issue_certificate.
	frappe.db.add_index("LMS Certificate", ["member", "course", "batch_name"])


@frappe.whitelist(methods=["POST"])
def generate_batch_certificates(batch: str, details: dict) -> dict:
	"""One certificate per student of the batch, inserted under the caller's own
	LMS Certificate permissions. Returns the failures rather than stopping at one."""
	if not isinstance(batch, str):
		frappe.throw(_("Batch must be a string."))
	if isinstance(details, str):
		details = json.loads(details)
	if not isinstance(details, dict):
		frappe.throw(_("Details must be an object."))

	frappe.has_permission("LMS Batch", "read", doc=batch, throw=True)
	fields = ("issue_date", "expiry_date", "template", "published", "course")
	values = {field: details.get(field) for field in fields}
	values["evaluator"] = get_evaluator_by_username(details.get("evaluator_username"))

	results = [_insert_batch_certificate(batch, member, values) for member in get_batch_members(batch)]
	errors = [error for error in results if error]
	return {"created": len(results) - len(errors), "errors": errors}


def _insert_batch_certificate(batch: str, member: str, values: dict) -> str | None:
	"""The error message if the insert fails, else None."""
	frappe.db.savepoint("batch_certificate")
	try:
		frappe.get_doc(
			{"doctype": "LMS Certificate", "batch_name": batch, "member": member, **values}
		).insert()
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.db.rollback(save_point="batch_certificate")
		return str(e) or _("Unable to generate certificate")
	finally:
		frappe.clear_messages()


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_certification_details(course: str) -> dict:
	"""Everything the certification CTA and page need about one course.

	`title` and `evaluator` are served here because LMS Student has no read
	permission on LMS Course, so a client-side frappe.client.get_value for them
	fails for the learner the page exists for.
	"""
	# Unreachable while require_type_annotated_api_methods is on, since frappe
	# coerces the argument first. This is the guard for every other caller.
	if not isinstance(course, str):
		frappe.throw(_("course must be a string"))

	membership = None
	filters = {"course": course, "member": frappe.session.user}

	if frappe.db.exists("LMS Enrollment", filters):
		membership = frappe.db.get_value(
			"LMS Enrollment",
			filters,
			["name", "purchased_certificate"],
			as_dict=1,
		)

	# Same gate as get_course_details: an unenrolled, non-staff caller can only
	# see a published course, or they can enumerate titles that were never
	# meant to be visible. A course that doesn't exist isn't gated here.
	is_course_published = frappe.db.get_value("LMS Course", course, "published")
	course_exists = is_course_published is not None
	if course_exists and not is_course_published and not can_author_course(course) and not membership:
		frappe.throw(_("You do not have permission to view this course."), frappe.PermissionError)

	details = (
		frappe.db.get_value(
			"LMS Course",
			course,
			["title", "paid_certificate", "evaluation", "enable_certification"],
			as_dict=1,
		)
		or frappe._dict()
	)
	details.paid_certificate = details.paid_certificate and details.enable_certification
	certificate = get_latest_certificate(frappe.session.user, course)
	# check_can_book_evaluation's rule: enrolled in a published, evaluated course, certificate bought if sold.
	can_book_evaluation = bool(
		membership
		and is_course_published
		and details.evaluation
		and (not details.paid_certificate or membership.purchased_certificate)
	)
	graders = get_active_graders(course) if can_book_evaluation else []

	return {
		"title": details.title,
		"membership": membership,
		"paid_certificate": details.paid_certificate,
		"can_book_evaluation": can_book_evaluation,
		"has_evaluator": bool(graders),
		"evaluator": frappe.session.user if frappe.session.user in graders else None,
		"certificate": certificate,
	}
