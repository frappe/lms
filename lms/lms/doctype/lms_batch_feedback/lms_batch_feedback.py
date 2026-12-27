# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket, Case
from frappe.query_builder.functions import Avg, Count, NullIf, Sum
from frappe.utils import cint, flt
from pypika.queries import Table
from pypika.terms import Criterion, LiteralValue, Term

from lms.lms.access.batch import authored_batch_condition, is_batch_staff
from lms.lms.access.course import render_condition, validate_filed_for_self
from lms.lms.feedback import LATEST_COMMENTS, is_low_rating
from lms.lms.learner_methods import allow_learners
from lms.lms.locking import locked_count
from lms.lms.roles import Member

RATING_FIELDS = ("content", "instructors", "value")


class LMSBatchFeedback(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		batch: DF.Link
		content: DF.Rating
		feedback: DF.SmallText
		instructors: DF.Rating
		member: DF.Link
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
		value: DF.Rating
	# end: auto-generated types

	def validate(self) -> None:
		validate_filed_for_self(self, "member")
		self.validate_member_is_enrolled()
		self.validate_one_per_member()

	def after_insert(self) -> None:
		# validate_one_per_member reads a snapshot that misses feedback committed while this
		# request waited on the enrollment lock.
		if locked_count("LMS Batch Feedback", {"batch": self.batch, "member": self.member}) > 1:
			self.throw_already_given()

	def validate_member_is_enrolled(self) -> None:
		# Locked, so one member's feedback saves run in turn for validate_one_per_member.
		enrollment = frappe.db.get_value(
			"LMS Batch Enrollment", {"batch": self.batch, "member": self.member}, "name", for_update=True
		)
		if not enrollment:
			frappe.throw(
				_("{0} is not enrolled in batch {1}, so cannot give feedback on it.").format(
					frappe.bold(self.member_name), frappe.bold(self.batch)
				),
				frappe.PermissionError,
				title=_("Not enrolled in batch"),
			)

	def validate_one_per_member(self) -> None:
		"""Each response counts in the batch's averages, so a member gives one."""
		filters = {"batch": self.batch, "member": self.member, "name": ["!=", self.name]}
		if frappe.db.exists("LMS Batch Feedback", filters):
			self.throw_already_given()

	def throw_already_given(self) -> None:
		frappe.throw(_("You have already given feedback on this batch."))


# email-ids: learners may read and give feedback through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_own_feedback(batch: str) -> dict | None:
	"""The caller's feedback on `batch`, ratings out of 1."""
	return frappe.db.get_value(
		"LMS Batch Feedback",
		{"batch": batch, "member": frappe.session.user},
		["name", "feedback", *RATING_FIELDS],
		as_dict=True,
	)


@allow_learners
@frappe.whitelist(methods=["POST"])
def submit_feedback(
	batch: str, content: float, instructors: float, value: float, feedback: str | None = None
) -> str:
	"""Record the caller's feedback on `batch`. validate requires a batch enrollment."""
	doc = frappe.get_doc(
		{
			"doctype": "LMS Batch Feedback",
			"batch": batch,
			"member": frappe.session.user,
			"feedback": feedback,
			"content": content,
			"instructors": instructors,
			"value": value,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own feedback; validate checks the enrollment
	doc.insert(ignore_permissions=True)
	return doc.name


def has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
	"""Staff DocPerm rows narrowed to reading the batches the user instructs or evaluates:
	what learners wrote about them is not theirs to change. A learner keeps their own
	feedback. A save is asked with the submitted row: member and batch are set_only_once,
	so it cannot re-home one."""
	user = user or frappe.session.user
	if Member(user).is_moderator or doc.get("member") == user:
		return True
	return ptype in ("read", "report", "export") and is_batch_staff(doc.get("batch"), user=user)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`, as SQL."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""
	feedback = frappe.qb.DocType("LMS Batch Feedback")
	member = LiteralValue(frappe.db.escape(user))
	return render_condition(
		Bracket((feedback.member == member) | authored_batch_condition(feedback.batch, user))
	)


def feedback_summary(batch: str) -> dict:
	"""Averages, the low-rated response count and the latest comments of a batch's
	feedback. The caller checks access, as get_batch_dashboard_stats does."""
	feedback = frappe.qb.DocType("LMS Batch Feedback")
	columns = [Count("*").as_("responses"), _low_response_count(feedback).as_("low_responses")]
	for field in RATING_FIELDS:
		columns.append(Avg(NullIf(feedback[field], 0)).as_(f"average_{field}"))

	totals = frappe.qb.from_(feedback).select(*columns).where(feedback.batch == batch).run(as_dict=True)[0]

	return {
		"responses": cint(totals.responses),
		"low_responses": cint(totals.low_responses),
		"averages": {field: flt(flt(totals[f"average_{field}"]) * 5, 1) for field in RATING_FIELDS},
		"latest": feedback_rows(batch, start=0, page_length=LATEST_COMMENTS),
	}


def feedback_rows(batch: str, *, low_only: bool = False, start: int, page_length: int) -> list:
	feedback = frappe.qb.DocType("LMS Batch Feedback")
	query = (
		frappe.qb.from_(feedback)
		.select(
			feedback.name,
			feedback.member_name,
			feedback.member_image,
			feedback.feedback,
			feedback.creation,
			*(feedback[field] for field in RATING_FIELDS),
		)
		.where(feedback.batch == batch)
		.orderby(feedback.creation, order=frappe.qb.desc)
		.orderby(feedback.name, order=frappe.qb.desc)
	)
	if low_only:
		query = query.where(_is_low_response(feedback))
	if page_length:
		query = query.limit(page_length).offset(start)

	# `member` is the student's login email; nothing here returns it.
	rows = query.run(as_dict=True)
	for row in rows:
		for field in RATING_FIELDS:
			row[field] = round(flt(row[field]) * 5)
	return rows


def _is_low_response(feedback: Table) -> Criterion:
	content, instructors, value = (is_low_rating(feedback[field]) for field in RATING_FIELDS)
	return content | instructors | value


def _low_response_count(feedback: Table) -> Term:
	return Sum(Case().when(_is_low_response(feedback), 1).else_(0))


def on_doctype_update() -> None:
	frappe.db.add_index("LMS Batch Feedback", ["batch", "member"])
