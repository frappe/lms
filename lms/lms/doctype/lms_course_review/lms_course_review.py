# Copyright (c) 2021, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from lms.lms.html_sanitizer import to_plain_text
from lms.lms.locking import locked_count


class LMSCourseReview(Document):
	def validate(self):
		# A review is plain text: the app shows it as text, and the testimonials web
		# template prints it into a page.
		self.review = to_plain_text(self.review)
		self.validate_enrollment()
		self.validate_if_already_reviewed()

	def after_insert(self):
		# validate_if_already_reviewed reads a snapshot that misses a review committed while
		# this request waited on the enrollment lock.
		if locked_count("LMS Course Review", {"course": self.course, "owner": self.owner}) > 1:
			self.throw_already_reviewed()

	def validate_enrollment(self):
		# Locked, so one member's review saves run in turn.
		enrollment = frappe.db.get_value(
			"LMS Enrollment", {"course": self.course, "member": self.owner}, "name", for_update=True
		)
		if not enrollment:
			frappe.throw(_("You must be enrolled in the course to submit a review"))

	def validate_if_already_reviewed(self):
		# Checked on update too, so a review can't be moved onto a course its owner
		# already reviewed. The row itself is left out so it can still be edited.
		if frappe.db.exists(
			"LMS Course Review",
			{"course": self.course, "owner": self.owner, "name": ("!=", self.name)},
		):
			self.throw_already_reviewed()

	def throw_already_reviewed(self):
		frappe.throw(_("You have already reviewed this course"))


def on_doctype_update():
	# after_insert locks the reviews it counts: without this, every review of the course.
	frappe.db.add_index("LMS Course Review", ["course", "owner"])
