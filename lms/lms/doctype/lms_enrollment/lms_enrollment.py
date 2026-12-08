# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.database.database import savepoint
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils.telemetry import capture

from lms.lms.access.batch import authored_batch_condition, can_author_batch
from lms.lms.locking import locked_count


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
		from lms.lms.doctype.lms_program.lms_program import queue_progress_recount

		queue_progress_recount(self.member)
		self.recount_if_member_type_changed()

	def recount_if_member_type_changed(self):
		before = self.get_doc_before_save()
		if (
			before
			and before.member_type != self.member_type
			and "Student" in (before.member_type, self.member_type)
		):
			_update_course_enrollments(self.course, increment=self.member_type == "Student")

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

		if not self.managed_by_caller():
			self.validate_open_to_learners()

	def validate_open_to_learners(self):
		course = frappe.db.get_value(
			"LMS Course",
			self.course,
			["published", "upcoming", "disable_self_learning", "paid_course"],
			as_dict=True,
		)
		if course.disable_self_learning:
			frappe.throw(
				_(
					"You cannot enroll in this course as self-learning is disabled. Please contact the Administrator."
				)
			)

		if not course.published:
			frappe.throw(_("You cannot enroll in an unpublished course."))

		# A paid enrollment is let in: the learner has paid by now.
		if course.upcoming and not self.flags.via_payment:
			frappe.throw(_("This course is not open for enrollment yet."))

		if course.paid_course and not frappe.db.exists(
			"LMS Payment",
			{
				"payment_for_document_type": "LMS Course",
				"payment_for_document": self.course,
				"member": self.member,
				"payment_received": True,
				"payment_for_certificate": 0,
			},
		):
			frappe.throw(_("You need to complete the payment for this course before enrolling."))

		if not self.flags.via_payment:
			from lms.lms.doctype.lms_program.lms_program import check_course_order

			check_course_order(self.course, self.member)

	def complete_lesson(self, lesson: str) -> float:
		"""Complete `lesson` once its quizzes, assignments, exercises and enforced video are
		done. Returns the course progress. Acts for the session user, who is the member."""
		from lms.lms.doctype.course_lesson.course_lesson import can_complete_lesson

		self.check_lesson_open(lesson)
		has_progress = frappe.db.exists("LMS Course Progress", {"lesson": lesson, "member": self.member})
		completed = not has_progress and can_complete_lesson(lesson, self.member)
		if completed:
			self.add_progress(lesson, "Complete")
		return self.update_progress(lesson, completed)

	def save_scorm_progress(self, lesson: str, is_complete: bool, scorm_content: str | None) -> float:
		"""Keep the member's place in a SCORM lesson, or complete it once the package reports
		completion and the lesson's requirements are met. Returns the course progress."""
		from lms.lms.doctype.course_lesson.course_lesson import can_complete_lesson, is_scorm_lesson

		if not is_scorm_lesson(lesson):
			frappe.throw(_("This lesson is not a SCORM package."))
		self.check_lesson_open(lesson)
		row = frappe.db.get_value(
			"LMS Course Progress", {"lesson": lesson, "member": self.member}, ["name", "status"], as_dict=True
		)
		if row and row.status == "Complete":
			return self.update_progress(lesson, completed=False)
		completed = bool(is_complete) and can_complete_lesson(lesson, self.member)
		status = "Complete" if completed else "Partially Complete"
		scorm_content = "" if completed else scorm_content
		if row:
			frappe.db.set_value(
				"LMS Course Progress", row.name, {"status": status, "scorm_content": scorm_content}
			)
		else:
			self.add_progress(lesson, status, scorm_content)
		return self.update_progress(lesson, completed)

	def check_lesson_open(self, lesson: str) -> None:
		"""A sequential course's gate is unlocked by these writes, so a locked lesson is refused
		here; the lesson a learner is on is the first incomplete one, never locked."""
		from lms.lms.access.lesson import get_locked_lessons

		if lesson in get_locked_lessons(self.course):
			frappe.throw(
				_("Complete the previous lesson before marking this one as done."),
				frappe.PermissionError,
			)

	def add_progress(self, lesson: str, status: str, scorm_content: str | None = None) -> None:
		progress = frappe.get_doc(
			{
				"doctype": "LMS Course Progress",
				"lesson": lesson,
				"member": self.member,
				"status": status,
				"scorm_content": scorm_content,
			}
		)
		try:
			# nosemgrep: lms-unjustified-ignore-permissions - the member's own progress, after the lock, gate and requirement checks
			progress.insert(ignore_permissions=True)
		except frappe.UniqueValidationError:
			pass  # a concurrent request recorded it

	def update_progress(self, lesson: str, completed: bool) -> float:
		"""Recount the progress and point current_lesson at the next lesson once this one is
		completed, otherwise at this one."""
		from lms.lms.doctype.course_lesson.course_lesson import get_next_lesson
		from lms.lms.utils import get_course_progress, is_demo_course

		next_lesson = get_next_lesson(self.course, lesson) if completed else None
		progress = get_course_progress(self.course, self.member, for_update=True)
		if not is_demo_course(self.course):
			capture("course_progress", "lms")
		update_enrollment(self.name, {"current_lesson": next_lesson or lesson, "progress": progress})
		frappe.publish_realtime(
			event="update_lesson_progress",
			user=self.member,
			message={"course": self.course, "lesson": lesson, "progress": progress},
			after_commit=True,
		)
		return progress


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


@frappe.whitelist(methods=["POST"])
def enroll_in_course(course: str) -> str:
	"""Enroll the caller in `course`. before_insert checks publishing, self-learning and payment."""
	if not frappe.db.exists("LMS Course", course):
		frappe.throw(_("Course not found."), frappe.DoesNotExistError)
	enrollment = frappe.get_doc(
		{"doctype": "LMS Enrollment", "course": course, "member": frappe.session.user}
	)
	# email-ids: learners may enroll through REST again once no user ID is an email.
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own enrollment, checked in before_insert
	enrollment.insert(ignore_permissions=True)
	return enrollment.name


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
	# A raw write skips Document.validate_set_only_once, so hold the same line here.
	set_only_once = {df.fieldname for df in enrollment.meta.get_set_only_once_fields()}
	for field in values:
		if not enrollment.meta.get_field(field):
			frappe.throw(_("{0} is not a field on LMS Enrollment").format(field))
		if field in set_only_once and (values[field] or None) != (enrollment.get(field) or None):
			frappe.throw(
				_("Value cannot be changed for {0}").format(frappe.bold(enrollment.meta.get_label(field))),
				frappe.CannotChangeConstantError,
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
	# enrollment_from_batch is set_only_once, so a save cannot repoint it.
	batch = doc.get("enrollment_from_batch")
	if batch and can_author_batch(batch, user=user):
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


# Level-1 fields on LMS Enrollment that a course author sets here: can_enroll_others above authorised them for this course, which no DocPerm role can say.
ENROLLMENT_PURCHASE_FIELDS = ("purchased_certificate", "payment")


@frappe.whitelist(methods=["POST"])
def enroll_students_in_course(
	course: str,
	members: list | str,
	purchased_certificate: bool = False,
	payment_details: dict | str | None = None,
	linked_payments: dict | str | None = None,
	member_payment_details: dict | str | None = None,
) -> dict:
	"""Enroll each member, a username or email, in the course; one who cannot be enrolled is
	reported in `errors`, except emails from a non-Moderator, which all go to `emails`. With
	`purchased_certificate`, members already enrolled are upgraded to the certificate instead.
	`member_payment_details` overrides payment values and address for named members."""
	# Imported here: bulk_enrollment reaches this module back through lms.lms.utils.
	from lms.lms.bulk_enrollment import (
		can_enroll_others,
		enroll_each,
		get_paid_kind,
		parse_members,
		parse_payment_args,
		require_user,
		resolve_payment,
	)

	if not isinstance(course, str) or not frappe.db.exists("LMS Course", course):
		frappe.throw(_("Invalid course."))
	if not can_enroll_others("LMS Course", course):
		frappe.throw(_("You cannot enroll students in this course."), frappe.PermissionError)
	if not isinstance(purchased_certificate, bool | int) or purchased_certificate not in (0, 1):
		frappe.throw(_("Purchased certificate must be true or false."))
	if not isinstance(members, list | str):
		frappe.throw(_("Members must be a list of users."))
	if not all(
		isinstance(arg, dict | str | None)
		for arg in (payment_details, linked_payments, member_payment_details)
	):
		frappe.throw(_("Payment arguments must be JSON objects."))

	purchased_certificate = bool(purchased_certificate)
	kind = get_paid_kind("LMS Course", course, purchased_certificate)
	if purchased_certificate and kind == "course":
		frappe.throw(
			_(
				"The certificate cannot be bought separately on a paid course. Turn off the certificate switch and try again."
			)
		)
	has_payments = payment_details is not None or linked_payments is not None
	if has_payments:
		if kind is None:
			frappe.throw(_("Payments can only be recorded for a paid course or a purchased certificate."))

	members = parse_members(members)
	details, linked, member_details = parse_payment_args(
		payment_details, linked_payments, member_payment_details, members
	)
	for_certificate = kind == "certificate"

	def enroll_one(member: str) -> str:
		user = require_user(member)
		# Same lock order as LMSEnrollment.validate_duplicate_enrollment: course first.
		frappe.db.get_value("LMS Course", course, "name", for_update=True)
		existing = frappe.db.get_value(
			"LMS Enrollment",
			{"course": course, "member": user.name},
			["name", "purchased_certificate"],
			as_dict=True,
			for_update=purchased_certificate,
		)
		if existing and purchased_certificate and existing.purchased_certificate:
			frappe.throw(_("Certificate already purchased by {0}.").format(user.full_name))

		payment = resolve_payment(
			user, member, "LMS Course", course, for_certificate, details, linked, member_details
		)
		if has_payments and not payment:
			frappe.throw(
				_("No payment was given for {0}. Add a payment for this student.").format(user.full_name)
			)

		if existing and purchased_certificate:
			enrollment = frappe.get_doc("LMS Enrollment", existing.name)
			enrollment.purchased_certificate = 1
			if payment:
				enrollment.payment = payment
			enrollment.flags.ignore_permlevel_for_fields = ENROLLMENT_PURCHASE_FIELDS
			enrollment.save()
			return "upgraded"

		enrollment = frappe.get_doc(
			{
				"doctype": "LMS Enrollment",
				"course": course,
				"member": user.name,
				"purchased_certificate": int(purchased_certificate),
				"payment": payment,
			}
		)
		enrollment.flags.ignore_permlevel_for_fields = ENROLLMENT_PURCHASE_FIELDS
		enrollment.insert()
		return "added"

	outcomes, errors = enroll_each(members, enroll_one)
	return {
		"added": outcomes.get("added", []),
		"upgraded": outcomes.get("upgraded", []),
		"emails": outcomes.get("emails", []),
		"errors": errors,
	}
