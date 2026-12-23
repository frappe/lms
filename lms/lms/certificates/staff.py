"""Certificates issued by an evaluator or for a whole batch."""

import json

import frappe
from frappe import _
from frappe.utils import get_fullname

from lms.lms.access.course import batch_offers_course, certifies
from lms.lms.doctype.lms_batch.lms_batch import get_batch_members
from lms.lms.doctype.lms_certificate.lms_certificate import evaluates_certificate, get_passed_evaluation
from lms.lms.roles import Member
from lms.lms.users.public import get_evaluator_by_username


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
	evaluation = get_passed_evaluation(key)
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

	course = details.get("course")
	if not details.get("template"):
		frappe.throw(_("Choose a certificate template."))
	if not certifies("LMS Batch", batch) or (course and not batch_offers_course(batch, course)):
		frappe.throw(_("You cannot certify the students of this batch."), frappe.PermissionError)
	# One request at a time, so a second one sees what the first one issued.
	frappe.db.get_value("LMS Batch", batch, "name", for_update=True)
	fields = ("issue_date", "expiry_date", "template", "published", "course")
	values = {field: details.get(field) for field in fields}
	values["evaluator"] = get_evaluator_by_username(details.get("evaluator_username"))

	needs_evaluation = bool(course and frappe.db.get_value("LMS Course", course, "evaluation"))
	results = [
		_insert_batch_certificate(batch, member, values, needs_evaluation)
		for member in get_batch_members(batch)
	]
	errors = [error for error in results if error]
	return {"created": len(results) - len(errors), "errors": errors}


def _insert_batch_certificate(batch: str, member: str, values: dict, needs_evaluation: bool) -> str | None:
	"""The error message if the insert fails, else None."""
	frappe.db.savepoint("batch_certificate")
	try:
		if needs_evaluation and not get_passed_evaluation(
			{"member": member, "course": values["course"], "batch_name": batch}
		):
			frappe.throw(_("{0} has not passed the evaluation.").format(get_fullname(member)))
		frappe.get_doc(
			{"doctype": "LMS Certificate", "batch_name": batch, "member": member, **values}
		).insert()
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.db.rollback(save_point="batch_certificate")
		return str(e) or frappe.flags.error_message or _("Unable to generate certificate")
	finally:
		frappe.clear_messages()
