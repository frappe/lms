# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import flt
from pypika.terms import LiteralValue

from lms.lms.people import can_grade, is_grader
from lms.lms.roles import Member


class LMSCertificateEvaluation(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		batch_name: DF.Link | None
		course: DF.Link
		date: DF.Date
		end_time: DF.Time | None
		evaluator: DF.Link | None
		evaluator_name: DF.Data | None
		member: DF.Link
		member_name: DF.Data | None
		rating: DF.Rating
		start_time: DF.Time
		status: DF.Literal["Pending", "In Progress", "Pass", "Fail"]
		summary: DF.SmallText | None
	# end: auto-generated types

	def validate(self) -> None:
		self.validate_not_own()
		self.validate_rating()

	def validate_not_own(self) -> None:
		if self.status in ("Pass", "Fail") and self.member == frappe.session.user:
			frappe.throw(_("You cannot grade your own evaluation."), frappe.PermissionError)

	def validate_rating(self) -> None:
		# Stored as a fraction of 5 stars.
		if not 0 <= flt(self.rating) <= 1:
			frappe.throw(_("Rating must be between 0 and 5."))
		if self.status not in ["Pending", "In Progress"] and self.rating == 0:
			frappe.throw(_("Rating cannot be 0"))

	def on_update(self) -> None:
		"""A graded evaluation completes its booking."""
		if self.status not in ("Pass", "Fail"):
			return
		booking = {
			"member": self.member,
			"course": self.course,
			"batch_name": self.batch_name or ("is", "not set"),
			"date": self.date,
			"start_time": self.start_time,
			"status": ("in", ("Upcoming", "Awaiting Result")),
		}
		frappe.db.set_value("LMS Certificate Request", booking, "status", "Completed")


def has_website_permission(doc: Document, ptype: str, user: str, verbose: bool = False) -> bool:
	user = user or frappe.session.user
	return Member(user).is_moderator or doc.member == user


def is_evaluation_admin(user: str | None = None) -> bool:
	user = user or frappe.session.user
	return Member(user).is_moderator


def has_permission(doc: LMSCertificateEvaluation, ptype: str = "read", user: str | None = None) -> bool:
	"""The LMS Evaluator DocPerm grants CRUD on the whole doctype, so without
	this every evaluator could grade, retitle or delete any other evaluator's
	evaluations over the generic REST path. Returning False is what denies them.

	`has_website_permission` above only covers portal routes; the desk, reports,
	Data Import and /api/resource never consult it.
	"""
	user = user or frappe.session.user
	if is_evaluation_admin(user):
		return True

	if ptype in ("read", "select", "print"):
		return doc.evaluator == user or doc.member == user

	if ptype == "create":
		# The caller picks `evaluator` on a new row, so trusting that field alone
		# would let any evaluator mint a Pass for any member on any course. Ask the
		# same question save_evaluation_details asks: who is assigned to this
		# course/batch? Members never create their own evaluation -- they book an
		# LMS Certificate Request that an evaluator or Moderator converts.
		return is_assigned_evaluator(doc, user)

	if ptype in ("write", "delete"):
		# The write check sees the caller's in-memory values, so ask the create
		# question of both those and the stored row: either alone lets an evaluator
		# move an evaluation onto, or off, a course they do not evaluate.
		stored = frappe.db.get_value(
			"LMS Certificate Evaluation",
			doc.name,
			["evaluator", "member", "course", "batch_name"],
			as_dict=True,
		)
		if not stored:
			return False
		if ptype == "delete":
			return is_assigned_evaluator(stored, user)
		# A write may come from whoever evaluates the stored row's course/batch now,
		# not only its previous grader, so a reassigned evaluator can regrade it.
		if not can_evaluate(user, stored.member, stored.course, stored.batch_name):
			return False
		return is_assigned_evaluator(doc, user)

	return False


def is_assigned_evaluator(evaluation: LMSCertificateEvaluation | frappe._dict, user: str) -> bool:
	return evaluation.evaluator == user and can_evaluate(
		user, evaluation.member, evaluation.course, evaluation.batch_name
	)


def can_evaluate(user: str, member: str, course: str, batch_name: str | None = None) -> bool:
	"""A Grader of the course/batch, or the evaluator on the member's live certificate
	request (only the request's staff set it). Either way only an LMS Evaluator grades."""
	if is_grader(user, course, batch_name):
		return True
	if not (member and course) or not can_grade(user):
		return False
	return bool(
		frappe.db.exists(
			"LMS Certificate Request",
			{
				"member": member,
				"course": course,
				"batch_name": batch_name or ("is", "not set"),
				"evaluator": user,
				"status": ("!=", "Cancelled"),
			},
		)
	)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of has_permission above: a hook is consulted on
	single-document reads but not on list queries, and this is the reverse, so
	registering one without the other leaves half the doctype open."""
	user = user or frappe.session.user
	if user == "Administrator":
		return ""

	if is_evaluation_admin(user):
		return ""

	evaluation = frappe.qb.DocType("LMS Certificate Evaluation")
	# LiteralValue around frappe.db.escape, not the bare string: pypika inlines a value
	# by doubling quotes alone, which leaves a backslash live on MariaDB. Bracket keeps
	# the OR together once the caller ANDs this onto the rest of the where clause.
	member = LiteralValue(frappe.db.escape(user))
	condition = Bracket((evaluation.evaluator == member) | (evaluation.member == member))
	return condition.get_sql(with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"')


@frappe.whitelist(methods=["POST"])
def grade_evaluation(request: str, status: str, rating: float = 0, summary: str | None = None) -> str:
	"""Record the evaluation of a booked request: status, a 0-5 rating and a summary.
	A member's other attempts keep their own grading.
	The request's evaluator or a Moderator may call. Returns the evaluation's name."""
	# The booking first, then the evaluation: the order in which moving a booking locks them.
	booking = frappe.get_doc("LMS Certificate Request", request, for_update=True)
	if booking.evaluator != frappe.session.user and not Member().is_moderator:
		frappe.throw(_("You are not the evaluator of this request."), frappe.PermissionError)
	if booking.status == "Cancelled":
		frappe.throw(_("This evaluation was cancelled."))

	# Serialise saves per member; the locking read below then sees rows another
	# request committed after this one's snapshot.
	frappe.db.get_value("User", booking.member, "name", for_update=True)
	key = {"member": booking.member, "course": booking.course, "batch_name": booking.batch_name or None}
	name = frappe.db.get_value(
		"LMS Certificate Evaluation",
		{
			**key,
			"batch_name": booking.batch_name or ("is", "not set"),
			"date": booking.date,
			"start_time": booking.start_time,
		},
		"name",
		order_by="creation desc",
		for_update=True,
	)
	doc = (
		frappe.get_doc("LMS Certificate Evaluation", name, for_update=True)
		if name
		else frappe.get_doc({"doctype": "LMS Certificate Evaluation", **key})
	)
	doc.update(
		{
			"evaluator": booking.evaluator,
			"date": booking.date,
			"start_time": booking.start_time,
			"end_time": booking.end_time,
			"status": status,
			"rating": flt(rating) / 5,
			"summary": summary,
		}
	)
	doc.save()
	return doc.name


def on_doctype_update() -> None:
	# Backs the locking (member, course, batch_name) read in grade_evaluation.
	frappe.db.add_index("LMS Certificate Evaluation", ["member", "course", "batch_name"])
	# Lets the list condition's `evaluator = user OR member = user` merge two indexes.
	frappe.db.add_index("LMS Certificate Evaluation", ["evaluator"])
