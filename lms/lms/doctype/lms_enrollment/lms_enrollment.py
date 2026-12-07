# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.database.database import savepoint
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import ceil

from lms.lms.access.batch import authored_batch_condition, can_author_batch
from lms.lms.locking import locked_count

IDENTITY_FIELDS = ("course", "member", "enrollment_from_batch")


class LMSEnrollment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		certificate: DF.Link | None
		course: DF.Link
		current_lesson: DF.Link | None
		enrollment_from_batch: DF.Link | None
		member: DF.Link
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
		member_type: DF.Literal["", "Student", "Mentor", "Staff"]
		member_username: DF.Data | None
		payment: DF.Link | None
		progress: DF.Float
		purchased_certificate: DF.Check
		role: DF.Literal["", "Member", "Admin"]
	# end: auto-generated types

	def on_trash(self):
		# A learner's results in a course built with AI link the enrollment, so they go with it.
		frappe.db.delete("LMS Lesson Evidence", {"enrollment": self.name})

	def before_insert(self):
		self.enforce_member_ownership()
		self.validate_duplicate_enrollment()
		self.validate_course_enrollment_eligibility()
		self.validate_owner()

	def enforce_member_ownership(self):
		"""The member is the caller, unless the caller manages the course or the
		row comes with a batch enrolment or a verified payment, which authorised its
		member already."""
		if self.flags.via_batch_enrollment or self.flags.via_payment or self.managed_by_caller():
			return
		if self.member and self.member != frappe.session.user:
			frappe.throw(_("You cannot enroll another user."), frappe.PermissionError)
		self.member = frappe.session.user

	def validate(self):
		validate_identity_unchanged(self, IDENTITY_FIELDS)
		self.enforce_server_managed_fields()

	def enforce_server_managed_fields(self):
		"""Revert progress / purchased_certificate to their server-set values for
		anyone who does not manage this enrolment."""
		if self.managed_by_caller():
			return

		previous = None if self.is_new() else self.get_doc_before_save()
		# Staff rows are the authors' own student view, which counts as no learner anywhere.
		defaults = {"progress": 0, "purchased_certificate": 0, "member_type": "Student", **AI_COURSE_DEFAULTS}
		for field, default in defaults.items():
			setattr(self, field, previous.get(field) if previous else default)

	def managed_by_caller(self) -> bool:
		"""A Moderator, a site administrator or an author of this course. A site-wide
		role alone (Course Creator, Batch Evaluator) does not make someone staff of
		every course, and neither does naming a batch: anyone may create one."""
		from lms.lms.access.course import can_author_course

		if self.flags.managed_by_caller is None:
			self.flags.managed_by_caller = can_author_course(self.course, user=frappe.session.user)
		return self.flags.managed_by_caller

	def validate_owner(self):
		"""Makes the member as the owner of the document so that users can update their progress"""
		if self.owner != self.member:
			self.owner = self.member

	def on_update(self):
		update_program_progress(self.member)

	def after_insert(self):
		self.validate_against_committed_rows()
		if self.member_type == "Student":
			_update_course_enrollments(self.course, increment=True)

	def after_delete(self):
		if self.member_type == "Student":
			_update_course_enrollments(self.course, increment=False)

	def validate_duplicate_enrollment(self):
		# Lock the course row first: see the note in
		# lms_batch_enrollment.validate_duplicate_members.
		frappe.db.get_value("LMS Course", self.course, "name", for_update=True)

		if frappe.db.exists("LMS Enrollment", {**self.duplicate_filters(), "name": ["!=", self.name]}):
			self.throw_duplicate()

	def validate_against_committed_rows(self):
		"""The duplicate check above reads a snapshot that misses a row committed while
		this request waited on the course lock. Recount with a read that sees it."""
		if locked_count("LMS Enrollment", self.duplicate_filters()) > 1:
			self.throw_duplicate()

	def duplicate_filters(self):
		return {"course": self.course, "member": self.member}

	def throw_duplicate(self):
		frappe.throw(_("Student is already enrolled in this course."), AlreadyEnrolledError)

	def validate_course_enrollment_eligibility(self):
		course_details = frappe.db.get_value(
			"LMS Course",
			self.course,
			["published", "disable_self_learning", "paid_course", "paid_certificate"],
			as_dict=True,
		)

		# A batch's learners take its courses through the batch, so its own checks
		# (seats, payment) stand in for these, self-learning included.
		if self.enrollment_from_batch:
			if not frappe.db.exists(
				"Batch Course", {"parent": self.enrollment_from_batch, "course": self.course}
			):
				frappe.throw(_("This batch is not associated with this course."))

			# Created while that batch enrolment is saved, before its row exists.
			if self.flags.via_batch_enrollment or frappe.db.exists(
				"LMS Batch Enrollment", {"batch": self.enrollment_from_batch, "member": self.member}
			):
				return

		managed = self.managed_by_caller()
		if course_details.disable_self_learning and not managed:
			frappe.throw(
				_(
					"You cannot enroll in this course as self-learning is disabled. Please contact the Administrator."
				)
			)

		if not course_details.published and not managed:
			frappe.throw(_("You cannot enroll in an unpublished course."))

		if course_details.paid_course and not managed:
			payment = frappe.db.exists(
				"LMS Payment",
				{
					"payment_for_document_type": "LMS Course",
					"payment_for_document": self.course,
					"member": self.member,
					"payment_received": True,
				},
			)

			if not payment:
				frappe.throw(_("You need to complete the payment for this course before enrolling."))


# What an AI course records about a learner: written by the server as they learn, never by them.
AI_COURSE_DEFAULTS = {
	"due_date": None,
	"score": 0,
	"started_on": None,
	"passed_on": None,
	"acknowledged_on": None,
	"signed_off_by": None,
	"tutor_persona": None,
	"learner_situations": None,
	"learner_situations_on": None,
	"learner_about": None,
	"learner_about_on": None,
}


class AlreadyEnrolledError(frappe.ValidationError):
	"""The member already has this enrolment."""


def save_unless_enrolled(doc: Document, **kwargs) -> bool:
	"""Save a new course or batch enrolment, or do nothing if the member already has it.

	validate's duplicate check reads this request's snapshot, so an enrolment another
	request committed meanwhile surfaces only on insert, from the unique index or the
	after-insert recount. A locking read before the insert would see it, but its gap
	lock deadlocks concurrent enrolments into neighbouring courses or batches. So the
	duplicate is rolled back to a savepoint here, with the message it raised."""
	messages = len(frappe.local.message_log)
	with savepoint(catch=(AlreadyEnrolledError, frappe.UniqueValidationError)):
		doc.save(**kwargs)
		return True
	del frappe.local.message_log[messages:]
	return False


def validate_identity_unchanged(doc: Document, fields: tuple[str, ...]):
	"""Eligibility and payment are checked on insert, so the fields they checked stay fixed."""
	if doc.is_new():
		return

	stored = frappe.db.get_value(doc.doctype, doc.name, fields, as_dict=True)
	for field in fields:
		stored_value = stored.get(field)
		attempted_value = doc.get(field)
		if (attempted_value or None) != (stored_value or None):
			_throw_identity_field_locked(
				doc.name, _(doc.meta.get_label(field)), stored_value, attempted_value
			)


def _throw_identity_field_locked(row: str, field_label: str, stored_value, attempted_value):
	frappe.throw(
		_("{0}: {1} cannot be changed from {2} to {3} after enrollment.").format(
			row, field_label, stored_value, attempted_value
		),
		frappe.CannotChangeConstantError,
	)


def update_program_progress(member):
	programs = frappe.get_all("LMS Program Member", {"member": member}, ["parent", "name"])

	for program in programs:
		total_progress = 0
		courses = frappe.get_all("LMS Program Course", {"parent": program.parent}, pluck="course")
		if not courses:
			continue

		for course in courses:
			progress = frappe.db.get_value("LMS Enrollment", {"course": course, "member": member}, "progress")
			progress = progress or 0
			total_progress += progress

		average_progress = ceil(total_progress / len(courses))
		frappe.db.set_value("LMS Program Member", program.name, "progress", average_progress)


def _update_course_enrollments(course, increment=True):
	LMSCourse = frappe.qb.DocType("LMS Course")
	value = 1 if increment else -1
	frappe.qb.update(LMSCourse).set(LMSCourse.enrollments, LMSCourse.enrollments + value).where(
		LMSCourse.name == course
	).run()


@contextmanager
def batched_enrollment_updates():
	"""Coalesce every enrollment write in this block into one write and one dispatch."""
	# A lesson completion writes the enrollment twice: LMS Course Progress.on_update
	# recalculates progress, then save_progress advances current_lesson. Dispatched
	# separately that is two on_updates: two webhook deliveries per completion, where
	# the pre-regression .save() delivered one. Batching restores the single event.
	if getattr(frappe.local, "lms_enrollment_batch", None) is not None:
		yield
		return

	frappe.local.lms_enrollment_batch = {}
	try:
		yield
		batch = frappe.local.lms_enrollment_batch
	finally:
		frappe.local.lms_enrollment_batch = None

	# One enrollment's on_update handler must not strand the rest of the batch unwritten.
	failed = []
	for name, values in batch.items():
		try:
			_write_enrollment(name, values)
		except Exception:
			frappe.log_error(title=f"Enrollment update failed: {name}")
			failed.append(name)

	if failed:
		frappe.throw(_("Could not update enrollments: {0}").format(", ".join(failed)))


def update_enrollment(name: str, values: dict):
	"""Write enrollment fields, firing the save doc events a raw set_value would skip."""
	batch = getattr(frappe.local, "lms_enrollment_batch", None)
	if batch is not None:
		batch.setdefault(name, {}).update(values)
		return

	_write_enrollment(name, values)


def _write_enrollment(name: str, values: dict):
	# Do not turn this back into enrollment.save(). Two near-simultaneous requests
	# (video-ended fires markProgress + trackVideoWatchDuration, which also writes
	# progress) raced there: both .save()s ran check_if_latest() and the second threw
	# TimestampMismatchError, swallowing whichever write arrived second. A raw
	# set_value skips that guard but fires no doc events at all, which is what
	# silently broke On Update webhooks / DocType Event scripts. So: write raw, then
	# dispatch on_update and on_change by hand, in the order .save() would.
	enrollment = frappe.get_doc("LMS Enrollment", name)
	for field in values:
		if not enrollment.meta.get_field(field):
			frappe.throw(_("{0} is not a field on LMS Enrollment").format(field))
		if field in IDENTITY_FIELDS:
			stored_value = enrollment.get(field)
			attempted_value = values[field]
			if (attempted_value or None) != (stored_value or None):
				_throw_identity_field_locked(
					enrollment.name, _(enrollment.meta.get_label(field)), stored_value, attempted_value
				)

	changed = {field: value for field, value in values.items() if enrollment.get(field) != value}
	if not changed:
		return

	# on_change handlers and Value Change notifications read doc_before_save. Rebuild
	# the snapshot from the values we already hold: load_doc_before_save() re-reads the
	# row FOR UPDATE (the lock this write exists to avoid), and a deepcopy would clone
	# the process-cached DocMeta along with it.
	enrollment._doc_before_save = frappe.get_doc(enrollment.as_dict())

	frappe.db.set_value("LMS Enrollment", name, changed, update_modified=False)
	enrollment.update(changed)
	enrollment.run_method("on_update")
	enrollment.run_method("on_change")


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""An enrolment belongs to its learner, to the authors of its course, and to
	the tagged instructors of the batch it came from: adding a learner to a batch
	enrols them in its courses as whoever added them."""
	# Local import: lms.lms.utils imports this module at load, and access.course imports utils.
	from lms.lms.access.course import course_record_has_permission

	user = user or frappe.session.user
	# A saved row is judged by its stored batch: enrollment_from_batch cannot change
	# after insert (validate_identity_unchanged).
	batch = (
		doc.get("enrollment_from_batch")
		if doc.is_new()
		else frappe.db.get_value(doc.doctype, doc.name, "enrollment_from_batch")
	)
	if batch and doc.get("enrollment_from_batch") == batch and can_author_batch(batch, user=user):
		return True
	return course_record_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`, as SQL."""
	from lms.lms.access.course import course_record_query_conditions, render_condition

	user = user or frappe.session.user
	course_scope = course_record_query_conditions(user, "LMS Enrollment")
	if not course_scope:
		return ""
	enrollment = frappe.qb.DocType("LMS Enrollment")
	batch_scope = render_condition(Bracket(authored_batch_condition(enrollment.enrollment_from_batch, user)))
	return f"({course_scope} or {batch_scope})"
