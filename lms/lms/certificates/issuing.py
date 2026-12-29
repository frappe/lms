"""Claiming a certificate, and which template it uses."""

from typing import TYPE_CHECKING, TypedDict

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate
from pypika import Case

from lms.lms.access.course import can_edit_course
from lms.lms.learner_methods import allow_learners
from lms.lms.people import get_active_graders
from lms.lms.roles import STAFF_ROLES

if TYPE_CHECKING:
	from lms.lms.doctype.lms_certificate.lms_certificate import LMSCertificate


def has_completed(course: str, member: str) -> bool:
	"""Whether `member` finished `course`, by their enrollment's progress: the one
	definition of completion every certificate path shares."""
	return flt(frappe.db.get_value("LMS Enrollment", {"course": course, "member": member}, "progress")) >= 100


def get_latest_certificate(member: str, course: str, *, for_update: bool = False) -> frappe._dict | None:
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


@allow_learners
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
	purchased = frappe.db.get_value(
		"LMS Enrollment", {"course": course, "member": member}, "purchased_certificate"
	)
	if purchased is None:
		frappe.throw(_("You are not enrolled in this course."), frappe.PermissionError)
	settings = frappe.db.get_value("LMS Course", course, ["evaluation", "paid_certificate"], as_dict=True)
	if settings.evaluation:
		frappe.throw(_("An evaluator issues this certificate after your evaluation."))
	if settings.paid_certificate and not cint(purchased):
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


def get_default_certificate_template() -> str:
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


@allow_learners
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
	# meant to be visible. A missing course answers the same.
	is_course_published = frappe.db.get_value("LMS Course", course, "published")
	if not is_course_published and not can_edit_course(course) and not membership:
		frappe.throw(_("You do not have permission to view this course."), frappe.PermissionError)

	details = (
		frappe.db.get_value(
			"LMS Course",
			course,
			["title", "paid_certificate", "evaluation"],
			as_dict=1,
		)
		or frappe._dict()
	)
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
