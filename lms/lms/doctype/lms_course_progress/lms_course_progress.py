# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.course import course_record_has_permission, course_record_query_conditions
from lms.lms.utils import PRIVILEGED_ROLES, recalculate_course_progress


class LMSCourseProgress(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		chapter: DF.Link | None
		course: DF.Link | None
		is_scorm_chapter: DF.Check
		lesson: DF.Link | None
		member: DF.Link | None
		member_name: DF.Data | None
		scorm_content: DF.LongText | None
		status: DF.Literal["Complete", "Partially Complete", "Incomplete"]
	# end: auto-generated types

	def validate(self):
		# Guards updates too; before_insert also calls it so member is bound before the
		# insert-time duplicate check below. The call is idempotent.
		self.enforce_member_ownership()
		self.lock_enrollment()

	def before_insert(self):
		self.enforce_member_ownership()
		if (
			self.member
			and self.lesson
			and frappe.db.exists("LMS Course Progress", {"member": self.member, "lesson": self.lesson})
		):
			frappe.throw(
				_("Progress is already recorded for this lesson."),
				frappe.UniqueValidationError,
			)

	def enforce_member_ownership(self):
		"""A non-privileged user may only record progress for their own account.

		Prevents mass-assignment IDOR via the generic REST API, where a student could
		POST a progress row for an arbitrary member and inflate that member's course
		completion. Privileged roles (instructors/moderators, and the server-side
		save_progress flow which runs with ignore_permissions) are exempt.
		"""
		if PRIVILEGED_ROLES & set(frappe.get_roles()):
			return
		if self.member and self.member != frappe.session.user:
			frappe.throw(
				_("You can only record progress for your own account."),
				frappe.PermissionError,
			)
		self.member = frappe.session.user

	def lock_enrollment(self):
		"""Before this row is written: on_update and after_delete recount under the
		enrolment lock, and _save_progress takes that lock before any progress row, so
		taking it after the write would order the two locks the other way round."""
		frappe.db.get_value(
			"LMS Enrollment", {"course": self.course, "member": self.member}, "name", for_update=True
		)

	def on_trash(self):
		self.lock_enrollment()

	def on_update(self):
		recalculate_course_progress(self.course, self.member)

	def after_delete(self):
		recalculate_course_progress(self.course, self.member)


def on_doctype_update():
	# count_completed_lessons_locked locks one enrolment's progress rows through it.
	frappe.db.add_index("LMS Course Progress", ["member", "course"])


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return course_record_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return course_record_query_conditions(user, "LMS Course Progress")
