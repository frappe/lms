# Copyright (c) 2021, Frappe and contributors
# For license information, please see license.txt

from typing import TypedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Case
from frappe.query_builder.functions import Avg, Count, NullIf, Sum
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, flt

from lms.lms.access.course import course_record_has_permission, course_record_query_conditions
from lms.lms.catalog.reviews import get_course_review_rows
from lms.lms.doctype.lms_course.lms_course import update_course_rating
from lms.lms.feedback import LATEST_COMMENTS, is_low_rating
from lms.lms.html_sanitizer import to_plain_text
from lms.lms.learner_methods import allow_learners
from lms.lms.locking import locked_count
from lms.lms.roles import Member
from lms.lms.users.public import hide_user_emails
from lms.lms.utils import can_read_course, guest_access_required


class LMSCourseReview(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		course: DF.Link
		rating: DF.Rating
		review: DF.SmallText | None
	# end: auto-generated types

	def validate(self) -> None:
		# A review is plain text: the app shows it as text, and the testimonials web
		# template prints it into a page.
		self.review = to_plain_text(self.review)
		self.validate_enrollment()
		self.validate_rating()
		self.validate_if_already_reviewed()

	def after_insert(self) -> None:
		# validate_if_already_reviewed reads a snapshot that misses a review committed while
		# this request waited on the enrollment lock.
		if locked_count("LMS Course Review", {"course": self.course, "owner": self.owner}) > 1:
			frappe.throw(_("You have already reviewed this course"))

	def on_update(self) -> None:
		update_course_rating(self.course)
		before = self.get_doc_before_save()
		if before and before.course != self.course:
			update_course_rating(before.course)

	def after_delete(self) -> None:
		update_course_rating(self.course)

	def validate_rating(self) -> None:
		# Stored out of 1, so a raw 5 or a negative would skew the course average.
		if not 0 < flt(self.rating) <= 1:
			frappe.throw(_("Pick a rating from 1 to 5 stars."))

	def validate_enrollment(self) -> None:
		# Locked, so one member's review saves run in turn.
		enrollment = frappe.db.get_value(
			"LMS Enrollment", {"course": self.course, "member": self.owner}, "name", for_update=True
		)
		if not enrollment:
			frappe.throw(_("You must be enrolled in the course to submit a review"))

	def validate_if_already_reviewed(self) -> None:
		# Checked on update too, so a review can't be moved onto a course its owner
		# already reviewed. The row itself is left out so it can still be edited.
		if frappe.db.exists(
			"LMS Course Review",
			{"course": self.course, "owner": self.owner, "name": ("!=", self.name)},
		):
			frappe.throw(_("You have already reviewed this course"))


class OwnReview(TypedDict):
	name: str
	rating: float | None
	review: str | None


# email-ids: learners may read and write their review through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["GET"])
def get_own_review(course: str) -> OwnReview | None:
	"""The caller's review of `course`, rating out of 1."""
	return frappe.db.get_value(
		"LMS Course Review",
		{"course": course, "owner": frappe.session.user},
		["name", "rating", "review"],
		as_dict=True,
	)


@allow_learners
@frappe.whitelist(methods=["POST"])
def save_review(course: str, rating: float, review: str | None = None) -> str:
	"""Create or update the caller's review of `course`. validate requires an enrollment."""
	# As validate refuses a course the caller is not in; the Link check would name a missing one.
	if not frappe.db.exists("LMS Course", course):
		frappe.throw(_("You must be enrolled in the course to submit a review"))
	name = frappe.db.get_value("LMS Course Review", {"course": course, "owner": frappe.session.user})
	doc = frappe.get_doc("LMS Course Review", name) if name else frappe.new_doc("LMS Course Review")
	doc.update({"course": course, "rating": rating, "review": review})
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own review; validate checks the enrollment
	doc.save(ignore_permissions=True)
	return doc.name


def course_review_summary(course: str) -> dict:
	"""The average rating, the low-rated count and the latest reviews of a course.
	The caller checks access, as get_course_dashboard_stats does."""
	review = frappe.qb.DocType("LMS Course Review")
	totals = (
		frappe.qb.from_(review)
		.select(
			Count("*").as_("responses"),
			Sum(Case().when(is_low_rating(review.rating), 1).else_(0)).as_("low_responses"),
			Avg(NullIf(review.rating, 0)).as_("average"),
		)
		.where(review.course == course)
		.run(as_dict=True)[0]
	)

	return {
		"responses": cint(totals.responses),
		"low_responses": cint(totals.low_responses),
		"average": flt(flt(totals.average) * 5, 1),
		"latest": course_review_rows(course, start=0, page_length=LATEST_COMMENTS),
	}


def course_review_rows(course: str, *, low_only: bool = False, start: int, page_length: int) -> list:
	"""A page of a course's reviews, newest first; every row when `page_length` is 0."""
	review = frappe.qb.DocType("LMS Course Review")
	user = frappe.qb.DocType("User")
	query = (
		frappe.qb.from_(review)
		.left_join(user)
		.on(user.name == review.owner)
		.select(
			review.name,
			user.full_name.as_("member_name"),
			user.user_image.as_("member_image"),
			review.review.as_("feedback"),
			review.rating,
			review.creation,
		)
		.where(review.course == course)
		.orderby(review.creation, order=frappe.qb.desc)
		.orderby(review.name, order=frappe.qb.desc)
	)
	if low_only:
		query = query.where(is_low_rating(review.rating))
	if page_length:
		query = query.limit(page_length).offset(start)

	# `owner` is the student's login email; nothing here returns it.
	rows = query.run(as_dict=True)
	for row in rows:
		row.member_name = row.member_name or _("Unknown student")
		# One decimal, not whole stars: stored ratings can hold half a star.
		row.rating = flt(flt(row.rating) * 5, 1)
	return rows


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""A review is its member's: staff read it, only a Moderator deletes it, and only the member
	edits it (through save_review, which skips this check)."""
	user = user or frappe.session.user
	if ptype == "delete":
		return Member(user).is_moderator
	if ptype == "write":
		return doc.owner == user
	return course_record_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return course_record_query_conditions(user, "LMS Course Review")


# nosemgrep: security.guest-whitelisted-method - can_read_course gates it: guests get [] unless guest access is on and the course is published.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_reviews(course: str) -> list[dict]:
	"""Reviews of a course the caller may read, newest first, without reviewer emails."""
	if not can_read_course(course):
		return []

	return hide_user_emails(get_course_review_rows(course), "owner")


def on_doctype_update() -> None:
	# Backs the locking read in LMSCourseReview.after_insert.
	frappe.db.add_index("LMS Course Review", ["course", "owner"])
