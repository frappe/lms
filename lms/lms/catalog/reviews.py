"""Course ratings and review rows."""

import frappe
from frappe.query_builder.functions import Avg
from frappe.utils import cint, flt


def get_average_rating(course: str) -> float | None:
	review = frappe.qb.DocType("LMS Course Review")
	average = frappe.qb.from_(review).select(Avg(review.rating)).where(review.course == course).run()[0][0]
	return None if average is None else flt(average) * get_rating_scale()


def get_rating_scale() -> int:
	"""A rating is stored from 0 to 1; reviews show it out of the field's stars."""
	return cint(frappe.get_meta("LMS Course Review").get_field("rating").options) or 5


def get_course_review_rows(course: str) -> list:
	"""Every review row, ungated: the course rating hook averages courses whose
	page nobody may open."""
	reviews = frappe.get_all(
		"LMS Course Review",
		{"course": course},
		["name", "review", "rating", "owner", "creation"],
		order_by="creation desc",
	)

	owners = frappe.get_all(
		"User",
		{"name": ("in", {review.owner for review in reviews})},
		["name", "username", "full_name", "user_image"],
	)
	# Without `name`: a user ID can be an email.
	details = {owner.pop("name"): owner for owner in owners}
	scale = get_rating_scale()
	for review in reviews:
		review.rating = (review.rating or 0) * scale
		review.owner_details = details.get(review.owner)

	return reviews
