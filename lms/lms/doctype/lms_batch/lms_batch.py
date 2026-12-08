# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

import hashlib
from datetime import date, timedelta
from typing import TypedDict

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, cint, get_email_address, get_time, getdate, nowdate
from pypika.terms import LiteralValue

from lms.lms.access.assessment import administrable_assessment_names
from lms.lms.access.authored import owns
from lms.lms.access.batch import (
	CONFERENCING_ACCOUNT_FIELDS,
	authored_batch_condition,
	can_author_batch,
	can_instruct_batch,
	can_run_live_classes,
	can_use_conferencing_account,
)
from lms.lms.access.course import courses_authored_by
from lms.lms.people import PeopleTable
from lms.lms.pricing import get_primary_currency, validate_prices
from lms.lms.roles import Member, get_email_addresses
from lms.lms.services.conferencing import ConferencingService
from lms.lms.student_view import batch_learners
from lms.lms.telemetry import forget_demo_batch
from lms.lms.utils import (
	answers_as_student,
	build_batch_details,
	build_course_details,
	can_view_batch,
	delete_discussions,
	format_timezone,
	generate_slug,
	get_assignment_details,
	get_exercise_details,
	get_instructors,
	get_lesson_index,
	get_lesson_url,
	get_lms_route,
	get_quiz_details,
	guest_access_allowed,
	guest_access_required,
	hide_user_emails,
	require_existing,
	set_evaluator_by_username,
	set_instructors_by_username,
	update_payment_record,
)


class LMSBatch(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.batch_course.batch_course import BatchCourse
		from lms.lms.doctype.course_instructor.course_instructor import CourseInstructor
		from lms.lms.doctype.lms_assessment.lms_assessment import LMSAssessment
		from lms.lms.doctype.lms_batch_timetable.lms_batch_timetable import LMSBatchTimetable
		from lms.lms.doctype.lms_price.lms_price import LMSPrice
		from lms.lms.doctype.lms_role_assignment.lms_role_assignment import LMSRoleAssignment
		from lms.lms.doctype.lms_timetable_legend.lms_timetable_legend import LMSTimetableLegend

		allow_future: DF.Check
		allow_late_enrollment: DF.Check
		allow_self_enrollment: DF.Check
		amount: DF.Currency
		assessment: DF.Table[LMSAssessment]
		batch_details: DF.TextEditor
		batch_details_raw: DF.HTMLEditor | None
		category: DF.Link | None
		certification: DF.Check
		conferencing_provider: DF.Literal["", "Zoom", "Google Meet"]
		confirmation_email_template: DF.Link | None
		courses: DF.Table[BatchCourse]
		currency: DF.Link | None
		custom_component: DF.Code | None
		custom_script: DF.Code | None
		description: DF.SmallText
		enable_country_prices: DF.Check
		end_date: DF.Date
		end_time: DF.Time
		evaluation: DF.Check
		evaluation_end_date: DF.Date | None
		google_meet_account: DF.Link | None
		instructors: DF.TableMultiSelect[CourseInstructor]
		last_enrollment_date: DF.Date | None
		medium: DF.Literal["Online", "Offline"]
		meta_image: DF.AttachImage | None
		notification_sent: DF.Check
		paid_batch: DF.Check
		people: DF.Table[LMSRoleAssignment]
		prices: DF.Table[LMSPrice]
		published: DF.Check
		seat_count: DF.Int
		show_live_class: DF.Check
		start_date: DF.Date
		start_reminder_sent: DF.Check
		start_time: DF.Time
		timetable: DF.Table[LMSBatchTimetable]
		timetable_legends: DF.Table[LMSTimetableLegend]
		timetable_template: DF.Link | None
		timezone: DF.Data
		title: DF.Data
		video_link: DF.Attach | None
		zoom_account: DF.Link | None
	# end: auto-generated types

	def before_insert(self):
		# Frappe fills an unset currency with the system default; a free one starts in the primary.
		if not self.paid_batch:
			self.currency = get_primary_currency()

	def before_validate(self):
		set_instructors_by_username(self)
		for course in self.courses:
			set_evaluator_by_username(course)

	def validate(self):
		self._validate_mandatory()
		self.validate_added_assessments_and_courses()
		self.validate_seats_left()
		self.validate_batch_end_date()
		self.validate_batch_time()
		self.validate_duplicate_courses()
		PeopleTable(self).sync()
		self.validate_payments_app()
		self.validate_amount_and_currency()
		validate_prices(self, self.amount, self.currency)
		self.validate_duplicate_assessments()
		self.validate_timetable()
		self.validate_evaluation_end_date()
		self.validate_late_enrollment()
		self.validate_conferencing_provider()
		if self.has_value_changed("start_date"):
			self.start_reminder_sent = 0

	def on_update(self):
		if self.has_value_changed("published") and self.published:
			frappe.enqueue(send_notification_for_published_batch, batch=self, enqueue_after_commit=True)

	def on_trash(self):
		"""Child tables (instructors, courses, timetable, legends) go with the batch itself."""
		self.validate_no_payments()
		frappe.db.delete("LMS Batch Enrollment", {"batch": self.name})
		frappe.db.delete("LMS Batch Feedback", {"batch": self.name})
		delete_discussions("LMS Batch", self.name)
		# A live class owns a calendar Event that only its own after_delete removes.
		for live_class in frappe.get_all("LMS Live Class", {"batch_name": self.name}, pluck="name"):
			# nosemgrep: lms-unjustified-ignore-permissions - the batch delete was authorised; its classes go with it
			frappe.delete_doc("LMS Live Class", live_class, ignore_permissions=True)
		# A coupon outlives one of the items it applies to.
		frappe.db.delete("LMS Coupon Item", {"reference_doctype": "LMS Batch", "reference_name": self.name})
		self._unlink_learner_records()

	def after_delete(self):
		forget_demo_batch(self.name)

	def validate_no_payments(self):
		"""Payments are money records, so a batch that has them is kept. Checked before
		anything is deleted; delete_doc would refuse it only after on_trash."""
		payments = frappe.db.count(
			"LMS Payment", {"payment_for_document_type": "LMS Batch", "payment_for_document": self.name}
		)
		if payments == 1:
			frappe.throw(_("This batch has a payment, so it can't be deleted."), frappe.LinkExistsError)
		if payments:
			frappe.throw(
				_("This batch has {0} payments, so it can't be deleted.").format(payments),
				frappe.LinkExistsError,
			)

	def _unlink_learner_records(self):
		"""Certificates, course enrollments and submissions outlive the batch that produced them."""
		for doctype in ("LMS Certificate", "LMS Certificate Request", "LMS Certificate Evaluation"):
			frappe.db.set_value(doctype, {"batch_name": self.name}, "batch_name", None)
		frappe.db.set_value(
			"LMS Enrollment", {"enrollment_from_batch": self.name}, "enrollment_from_batch", None
		)
		for doctype in (
			"LMS Quiz Submission",
			"LMS Assignment Submission",
			"LMS Programming Exercise Submission",
		):
			frappe.db.set_value(doctype, {"batch": self.name}, "batch", None)

	def autoname(self):
		if not self.name and self.title:
			self.name = generate_slug(self.title, "LMS Batch")

	def validate_added_assessments_and_courses(self):
		"""Checked against rows ADDED vs the stored batch, so existing rows survive an
		edit made by someone else. A Moderator adds anything."""
		user = frappe.session.user
		if Member(user).is_moderator:
			return
		self.validate_added_courses(user)

		stored_assessments = {
			(row.assessment_type, row.assessment_name)
			for row in frappe.get_all(
				"LMS Assessment",
				filters={"parent": self.name},
				fields=["assessment_type", "assessment_name"],
			)
		}
		added_assessments = [
			row
			for row in self.assessment
			if (row.assessment_type, row.assessment_name) not in stored_assessments
		]
		self._validate_added_assessments(added_assessments, user)

	def _validate_added_assessments(self, added_assessments, user):
		if not added_assessments:
			return

		by_type = {}
		for row in added_assessments:
			by_type.setdefault(row.assessment_type, set()).add(row.assessment_name)

		for assessment_type, names in by_type.items():
			# One query per assessment type in this batch, not one per row.
			administrable = set(frappe.db.sql_list(administrable_assessment_names(assessment_type, user)))
			unauthorised = names - administrable
			if unauthorised:
				frappe.throw(
					_("You are not authorized to add {0} to this batch.").format(next(iter(unauthorised))),
					frappe.PermissionError,
				)

	def validate_added_courses(self, user: str) -> None:
		"""A batch enrolls its learners in its courses past their price and publishing, so
		only a course's own instructors add it to a batch, new or not."""
		stored = (
			set()
			if self.is_new()
			else set(frappe.get_all("Batch Course", {"parent": self.name}, pluck="course"))
		)
		added = {row.course for row in self.courses if row.course not in stored}
		unauthorised = added - courses_authored_by(user, added)
		if unauthorised:
			title = frappe.db.get_value("LMS Course", next(iter(unauthorised)), "title")
			frappe.throw(
				_("You are not authorized to add {0} to this batch.").format(frappe.bold(title)),
				frappe.PermissionError,
			)

	def validate_batch_end_date(self):
		if getdate(self.end_date) < getdate(self.start_date):
			frappe.throw(_("Batch end date cannot be before the batch start date"))

	def validate_batch_time(self):
		if self.start_time and self.end_time:
			if get_time(self.start_time) >= get_time(self.end_time):
				frappe.throw(_("Batch start time cannot be greater than or equal to end time."))

	def validate_duplicate_courses(self):
		courses = [row.course for row in self.courses]
		duplicates = {course for course in courses if courses.count(course) > 1}
		if len(duplicates):
			title = frappe.db.get_value("LMS Course", next(iter(duplicates)), "title")
			frappe.throw(_("Course {0} has already been added to this batch.").format(frappe.bold(title)))

	def validate_payments_app(self):
		if self.paid_batch:
			installed_apps = frappe.get_installed_apps()
			if "payments" not in installed_apps:
				documentation_link = "https://docs.frappe.io/learning/setting-up-payment-gateway"
				frappe.throw(
					_(
						"Please install the Payments App to create a paid batch. Refer to the documentation for more details. {0}"
					).format(documentation_link)
				)

	def validate_amount_and_currency(self):
		if self.paid_batch and (not self.amount or not self.currency):
			frappe.throw(_("Amount and currency are required for paid batches."))

	def validate_duplicate_assessments(self):
		assessments = [row.assessment_name for row in self.assessment]
		for assessment in self.assessment:
			if assessments.count(assessment.assessment_name) > 1:
				title = frappe.db.get_value(assessment.assessment_type, assessment.assessment_name, "title")
				frappe.throw(
					_("Assessment {0} has already been added to this batch.").format(frappe.bold(title))
				)

	def validate_evaluation_end_date(self):
		if self.evaluation_end_date and getdate(self.evaluation_end_date) < getdate(self.end_date):
			frappe.throw(_("Evaluation end date cannot be less than the batch end date."))

	def validate_late_enrollment(self):
		if not self.allow_late_enrollment:
			self.last_enrollment_date = None
			return
		if not self.last_enrollment_date:
			frappe.throw(_("Set the last enrolment date to allow enrolment after the batch starts."))
		last = getdate(self.last_enrollment_date)
		if last < getdate(self.start_date) or last > getdate(self.end_date):
			frappe.throw(_("The last enrolment date must fall between the batch's start and end dates."))

	def validate_seats_left(self):
		if cint(self.seat_count) < 0:
			frappe.throw(_("Seat count cannot be negative."))

		students = frappe.db.count("LMS Batch Enrollment", batch_learners(self.name))
		if cint(self.seat_count) and cint(self.seat_count) < students:
			frappe.throw(_("There are no seats available in this batch."))

	def validate_timetable(self):
		for schedule in self.timetable:
			if schedule.start_time and schedule.end_time:
				if get_time(schedule.start_time) > get_time(schedule.end_time) or get_time(
					schedule.start_time
				) == get_time(schedule.end_time):
					frappe.throw(
						_("Row #{0} Start time cannot be greater than or equal to end time.").format(
							schedule.idx
						)
					)

				if get_time(schedule.start_time) < get_time(self.start_time) or get_time(
					schedule.start_time
				) > get_time(self.end_time):
					frappe.throw(
						_("Row #{0} Start time cannot be outside the batch duration.").format(schedule.idx)
					)

				if get_time(schedule.end_time) < get_time(self.start_time) or get_time(
					schedule.end_time
				) > get_time(self.end_time):
					frappe.throw(
						_("Row #{0} End time cannot be outside the batch duration.").format(schedule.idx)
					)

			if not schedule.date:
				frappe.throw(_("Row #{0} Date is required.").format(schedule.idx))

			date = getdate(schedule.date)
			if date < getdate(self.start_date) or date > getdate(self.end_date):
				frappe.throw(_("Row #{0} Date cannot be outside the batch duration.").format(schedule.idx))

	def validate_conferencing_provider(self):
		self.validate_conferencing_accounts()
		if self.is_new() or not self.conferencing_provider:
			return

		if self.conferencing_provider == "Google Meet":
			if not self.google_meet_account:
				frappe.throw(_("Please select a Google Meet account for this batch."))

			google_meet_settings = frappe.get_doc("LMS Google Meet Settings", self.google_meet_account)
			if not google_meet_settings.enabled:
				frappe.throw(
					_(
						"The selected Google Meet account is disabled. Please enable it or select another account."
					)
				)

			if not google_meet_settings.google_calendar:
				frappe.throw(
					_("Add a Google Calendar to the selected Google Meet account to use it for live classes.")
				)

		elif self.conferencing_provider == "Zoom":
			if not self.zoom_account:
				frappe.throw(_("Please select a Zoom account for this batch."))

	def validate_conferencing_accounts(self):
		"""An account newly set on the batch must be one the user may use. Not through the
		batch's stored account: that is the one being replaced."""
		for doctype, field in CONFERENCING_ACCOUNT_FIELDS.items():
			account = self.get(field)
			if (
				account
				and self.has_value_changed(field)
				and not can_use_conferencing_account(doctype, account)
			):
				frappe.throw(
					_(
						"You can't set this account on the batch. Choose your own account, or ask its owner or a Moderator to set it."
					),
					frappe.PermissionError,
				)

	def on_payment_authorized(self, payment_status):
		if payment_status in ["Authorized", "Completed"]:
			update_payment_record("LMS Batch", self.name)

	def schedule_live_class(self, details: "LiveClassDetails") -> Document:
		"""Schedule a class on the batch's own conferencing account, which validate let
		onto the batch. Only its editors and conductors may, checked before the provider is called."""
		if not can_run_live_classes(self.name):
			frappe.throw(
				_("Only the batch's editors and live class conductors can schedule live classes."),
				frappe.PermissionError,
			)
		if not frappe.has_permission("LMS Live Class", "create"):
			frappe.throw(
				_("You do not have permission to create a live class for this batch."), frappe.PermissionError
			)

		service = ConferencingService.for_document(self)
		live_class = frappe.get_doc(
			{**details, "doctype": "LMS Live Class", "batch_name": self.name, "host": frappe.session.user}
		)
		service.schedule(live_class)
		return live_class


class LiveClassDetails(TypedDict, total=False):
	title: str
	date: str
	time: str
	duration: int
	timezone: str
	description: str | None
	auto_recording: str


class ScheduledLiveClass(TypedDict):
	name: str
	title: str
	date: str
	time: str
	join_url: str | None


@frappe.whitelist(methods=["POST"])
def schedule_live_class(
	batch: str,
	title: str,
	date: str,
	time: str,
	duration: int,
	timezone: str,
	description: str | None = None,
	auto_recording: str = "No Recording",
) -> ScheduledLiveClass:
	"""Schedule a live class on the batch's Zoom or Google Meet account. Batch editors and conductors only."""
	details = LiveClassDetails(
		title=title,
		date=date,
		time=time,
		duration=duration,
		timezone=timezone,
		description=description,
		auto_recording=auto_recording,
	)
	live_class = frappe.get_doc("LMS Batch", batch).schedule_live_class(details)
	return ScheduledLiveClass(
		name=live_class.name,
		title=live_class.title,
		date=str(live_class.date),
		time=str(live_class.time),
		join_url=frappe.db.get_value("LMS Live Class", live_class.name, "join_url"),
	)


def send_notification_for_published_batch(batch):
	send_notification = frappe.db.get_single_value("LMS Settings", "send_notification_for_published_batches")
	if not send_notification:
		return

	if not batch.published:
		return
	if batch.notification_sent:
		return

	if send_notification == "Email":
		send_email_notification_for_published_batch(batch)
	else:
		send_system_notification_for_published_batch(batch)


def send_email_notification_for_published_batch(batch):
	brand_name = frappe.db.get_single_value("Website Settings", "app_name")
	brand_logo = frappe.db.get_single_value("Website Settings", "banner_image")
	subject = _("A new course has been published on {0}").format(brand_name)
	template = "published_batch_notification"
	students = frappe.get_all(
		"User", {"enabled": 1, "name": ("not in", frappe.STANDARD_USERS)}, pluck="email"
	)
	instructors = get_instructors("LMS Batch", batch.name)

	args = {
		"brand_logo": brand_logo,
		"brand_name": brand_name,
		"title": batch.title,
		"short_introduction": batch.description,
		"start_date": batch.start_date,
		"end_date": batch.end_date,
		"start_time": batch.start_time,
		"medium": batch.medium,
		"timezone": format_timezone(batch.timezone, batch.start_date),
		"instructors": instructors,
		"batch_url": frappe.utils.get_url(get_lms_route(f"batches/{batch.name}")),
	}

	frappe.sendmail(
		recipients=list(get_email_addresses(instructor.name for instructor in instructors)),
		bcc=students,
		subject=subject,
		template=template,
		args=args,
	)
	frappe.db.set_value("LMS Batch", batch.name, "notification_sent", 1)


def send_system_notification_for_published_batch(batch):
	students = frappe.get_all("User", {"enabled": 1}, pluck="name")
	instructors = frappe.get_all(
		"Course Instructor", {"parent": batch.name, "parenttype": "LMS Batch"}, pluck="instructor"
	)
	publisher = instructors[0] if instructors else batch.owner
	instructor_name = frappe.db.get_value("User", publisher, "full_name")
	notification = frappe._dict(
		{
			"subject": _("{0} has published a new batch {1}").format(
				frappe.bold(instructor_name), frappe.bold(batch.title)
			),
			"email_content": _(
				"A new batch '{0}' has been published that might interest you. Check it out!"
			).format(batch.title),
			"document_type": "LMS Batch",
			"document_name": batch.name,
			"from_user": publisher,
			"type": "Alert",
			"link": get_lms_route(f"batches/{batch.name}"),
		}
	)
	make_notification_logs(notification, students)
	frappe.db.set_value("LMS Batch", batch.name, "notification_sent", 1)


def get_enrollment_close_date(batch: str | dict) -> date | None:
	"""The last day, in the site's timezone, a learner can enroll: the start date, or
	the last enrolment date when late enrolment is on. `batch` is a name or a row
	carrying start_date, allow_late_enrollment and last_enrollment_date."""
	if isinstance(batch, str):
		batch = frappe.db.get_value(
			"LMS Batch", batch, ["start_date", "allow_late_enrollment", "last_enrollment_date"], as_dict=True
		)
	if not batch or not batch.get("start_date"):
		return None
	if batch.get("allow_late_enrollment") and batch.get("last_enrollment_date"):
		return getdate(batch.get("last_enrollment_date"))
	return getdate(batch.get("start_date"))


def is_enrollment_open(batch: str | dict) -> bool:
	"""Enrolment stays open through the close date, compared as site dates, the way the
	start date always has been. Seats are checked separately."""
	close_date = get_enrollment_close_date(batch)
	return bool(close_date) and getdate() <= close_date


class TimetableEntry(TypedDict, total=False):
	reference_doctype: str
	reference_docname: str
	title: str
	date: date
	start_time: timedelta
	end_time: timedelta
	milestone: int
	url: str | None
	completed: bool


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_batch_timetable(batch: str) -> list[TimetableEntry]:
	"""A batch's timetable by date, with its live classes when the batch shows them. For its
	learners and staff; each lesson, quiz and assignment carries the caller's own progress."""
	is_batch_student = frappe.db.exists(
		"LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user}
	)
	if not (is_batch_student or can_author_batch(batch)):
		frappe.throw(_("You do not have permission to see this batch's timetable."), frappe.PermissionError)

	timetable = frappe.get_all(
		"LMS Batch Timetable",
		filters={"parent": batch},
		fields=[
			"reference_doctype",
			"reference_docname",
			"date",
			"start_time",
			"end_time",
			"milestone",
			"name",
			"idx",
			"parent",
		],
		order_by="date",
	)

	show_live_class = frappe.db.get_value("LMS Batch", batch, "show_live_class")
	if show_live_class:
		live_classes = get_live_classes(batch)
		timetable.extend(live_classes)

	timetable = get_timetable_details(timetable)
	return timetable


def get_live_classes(batch):
	live_classes = frappe.get_all(
		"LMS Live Class",
		{"batch_name": batch},
		["name", "title", "date", "time as start_time", "duration", "join_url as url"],
		order_by="date",
	)
	for class_ in live_classes:
		class_.end_time = class_.start_time + timedelta(minutes=class_.duration)
		class_.reference_doctype = "LMS Live Class"
		class_.reference_docname = class_.name
		class_.icon = "icon-call"

	return live_classes


def get_timetable_details(timetable):
	for entry in timetable:
		entry.title = frappe.db.get_value(entry.reference_doctype, entry.reference_docname, "title")
		assessment = frappe._dict({"assessment_name": entry.reference_docname})

		if entry.reference_doctype == "Course Lesson":
			course = frappe.db.get_value(entry.reference_doctype, entry.reference_docname, "course")
			entry.url = get_lesson_url(course, get_lesson_index(entry.reference_docname))

			entry.completed = (
				True
				if frappe.db.exists(
					"LMS Course Progress",
					{
						"lesson": entry.reference_docname,
						"member": frappe.session.user,
						"status": "Complete",
					},
				)
				else False
			)

		elif entry.reference_doctype == "LMS Quiz":
			entry.url = "/quizzes"
			details = get_quiz_details(assessment, frappe.session.user)
			entry.update(details)

		elif entry.reference_doctype == "LMS Assignment":
			details = get_assignment_details(assessment, frappe.session.user)
			entry.update(details)

	timetable = sorted(timetable, key=lambda k: k["date"])
	return timetable


def send_batch_start_reminder() -> None:
	"""Daily: remind the learners of published batches starting tomorrow. One batch failing
	leaves the others, and a re-run reminds nobody twice."""
	batches = frappe.get_all(
		"LMS Batch",
		{"start_date": add_days(nowdate(), 1), "published": 1, "start_reminder_sent": 0},
		[
			"name",
			"title",
			"start_date",
			"start_time",
			"medium",
			"show_live_class",
			"evaluation",
			"evaluation_end_date",
		],
	)

	for batch in batches:
		frappe.db.savepoint("batch_start_reminder")
		try:
			students = frappe.get_all(
				"LMS Batch Enrollment", filters=batch_learners(batch.name), fields=["member", "member_name"]
			)
			for student in students:
				send_mail(batch, student)
			frappe.db.set_value("LMS Batch", batch.name, "start_reminder_sent", 1, update_modified=False)
		except Exception:
			frappe.db.rollback(save_point="batch_start_reminder")
			frappe.log_error(title=f"Could not remind the learners of batch {batch.name}")


def send_mail(batch, student):
	if batch.show_live_class:
		subject = _("Your batch {0} is starting tomorrow").format(batch.title)
		template = "batch_start_reminder"
	else:
		subject = _("You're enrolled in {0} – start whenever you're ready").format(batch.title)
		template = "batch_start_reminder_recorded"

	args = {
		"student_name": student.member_name,
		"title": batch.title,
		"start_date": batch.start_date,
		"start_time": batch.start_time,
		"medium": batch.medium,
		"name": batch.name,
		"evaluation": batch.evaluation,
		"evaluation_end_date": batch.evaluation_end_date,
	}

	frappe.sendmail(
		recipients=get_email_address(student.member),
		subject=subject,
		template=template,
		args=args,
		header=[_(f"Batch Start Reminder: {batch.title}"), "orange"],
	)


def has_permission(doc, ptype="read", user=None):
	user = user or frappe.session.user
	if user == "Guest" and not guest_access_allowed():
		return False

	if Member(user).is_moderator:
		return True

	if ptype not in ("read", "select", "print"):
		return can_change_batch(doc, ptype, user)

	return bool(
		can_author_batch(doc.name, user=user)
		or frappe.db.exists("LMS Batch Enrollment", {"batch": doc.name, "member": user})
		or frappe.db.get_value("LMS Batch", doc.name, "published")
	)


def can_change_batch(doc, ptype: str, user: str) -> bool:
	"""A new batch has no People yet; creation stays governed by the DocPerm grant.
	Graders and conductors read the batch; only editors change it, only owners delete it."""
	if doc.is_new():
		return True
	if ptype == "delete":
		return owns("LMS Batch", doc.name, user=user)
	return can_instruct_batch(doc.name, user=user)


def get_permission_query_conditions(user=None):
	"""List-read counterpart of has_permission above: published, enrolled, or authored."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""

	if user == "Guest" and not guest_access_allowed():
		return "1 = 0"

	batch = frappe.qb.DocType("LMS Batch")
	enrollment = frappe.qb.DocType("LMS Batch Enrollment")
	member = LiteralValue(frappe.db.escape(user))
	enrolled = frappe.qb.from_(enrollment).select(enrollment.batch).where(enrollment.member == member)
	condition = Bracket(
		(batch.published == 1) | batch.name.isin(enrolled) | authored_batch_condition(batch.name, user)
	)
	return condition.get_sql(with_namespace=True, quote_char="`" if frappe.db.db_type == "mariadb" else '"')


# nosemgrep: security.guest-whitelisted-method - the batch page's courses; guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(list)
@answers_as_student("LMS Batch")
def get_batch_courses(batch: str, student_view: str | None = None) -> list[dict]:
	"""Cards of a readable batch's courses that the caller may read."""
	if not can_view_batch(batch):
		return []

	courses = []
	course_list = frappe.get_all("Batch Course", {"parent": batch}, ["name", "course"])

	for course in course_list:
		details = build_course_details(course.course)
		if details.get("name"):
			details.batch_course = course.name
			courses.append(details)

	return courses


@frappe.whitelist(methods=["GET"])
def get_assessments(batch: str) -> list[dict]:
	"""A batch's assessments with the caller's own submission status, for its learners and staff."""
	member = frappe.session.user
	is_enrolled = frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member})
	if not is_enrolled and not can_author_batch(batch, user=member):
		frappe.throw(
			_("You are not authorized to view the assessments of this batch."), frappe.PermissionError
		)

	assessments = frappe.get_all(
		"LMS Assessment",
		{"parent": batch},
		["name", "assessment_type", "assessment_name"],
		order_by="idx",
	)

	for assessment in assessments:
		if assessment.assessment_type == "LMS Assignment":
			assessment = get_assignment_details(assessment, member)

		elif assessment.assessment_type == "LMS Quiz":
			assessment = get_quiz_details(assessment, member)

		elif assessment.assessment_type == "LMS Programming Exercise":
			assessment = get_exercise_details(assessment, member)

	return assessments


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - published batches, or the caller's own; guests only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(dict)
@answers_as_student("LMS Batch")
def get_batch_details(batch: str, student_view: str | None = None) -> dict:
	"""The batch page: fields, public instructors, courses, price and the caller's rights; {} if hidden."""
	return build_batch_details(batch)


@frappe.whitelist(methods=["POST"])
def remove_batch_assessments(batch: str, assessments: list):
	"""Drop assessment rows through the batch's own save, so its permissions and validate decide."""
	doc = frappe.get_doc("LMS Batch", batch)
	doc.set("assessment", [row for row in doc.assessment if row.name not in assessments])
	doc.save()


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_announcements(batch: str) -> list[dict]:
	"""A batch's announcements, newest first, for its learners and staff."""
	is_batch_student = frappe.db.exists(
		"LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user}
	)
	if not (is_batch_student or can_author_batch(batch)):
		frappe.throw(
			_("You do not have permission to access announcements for this batch."), frappe.PermissionError
		)

	communications = frappe.get_all(
		"Communication",
		filters={
			"reference_doctype": "LMS Batch",
			"reference_name": batch,
			"communication_type": "Communication",
			"communication_medium": "Email",
			"sent_or_received": "Sent",
			# Staff mail one colleague from the batch too; only a broadcast is an announcement.
			"lms_batch_announcement": 1,
		},
		fields=[
			"subject",
			"content",
			"recipients",
			"cc",
			"communication_date",
			"sender",
			"sender_full_name",
			"user",
		],
		order_by="communication_date desc",
	)
	# Only mail the batch's own staff sent is an announcement.
	senders = {row.user for row in communications if row.user}
	staff = {user for user in senders if can_author_batch(batch, user=user)}
	communications = [row for row in communications if row.user in staff]

	for communication in communications:
		communication.image = frappe.get_cached_value("User", communication.pop("user"), "user_image")

	return hide_user_emails(communications, "sender", "recipients", "cc")


def get_batch_members(batch: str) -> list[str]:
	return frappe.get_all("LMS Batch Enrollment", filters=batch_learners(batch), pluck="member")


@frappe.whitelist(methods=["POST"])
def send_batch_announcement(batch: str, subject: str, content: str) -> None:
	"""Mail an announcement to a batch's learners. Batch staff only. The learners are
	BCC'd and looked up here, so the author never holds their addresses; the To: is the
	author's own address, so replies come back to them."""
	for value in (batch, subject, content):
		if not isinstance(value, str):
			frappe.throw(_("Batch, subject and content must be strings."))

	frappe.has_permission("LMS Batch", "write", doc=batch, throw=True)
	if not get_batch_members(batch):
		frappe.throw(_("No students in this batch"))

	# Queued: saving the Communication for a large batch outlasts the proxy timeout.
	digest = hashlib.sha256(f"{subject}\n{content}".encode()).hexdigest()[:16]
	frappe.enqueue(
		_send_batch_announcement,
		queue="long",
		job_id=f"lms-batch-announcement-{batch}-{digest}",
		deduplicate=True,
		now=frappe.in_test,
		batch=batch,
		subject=subject,
		content=content,
		sender=frappe.session.user,
	)


def _send_batch_announcement(batch: str, subject: str, content: str, sender: str):
	from frappe.core.doctype.communication.email import _make

	communication = _make(
		doctype="LMS Batch",
		name=batch,
		recipients=frappe.utils.get_email_address(sender),
		bcc=", ".join(get_email_addresses(get_batch_members(batch))),
		subject=subject,
		content=content,
		send_email=1,
		add_signature=False,
	)
	frappe.db.set_value(
		"Communication", communication["name"], "lms_batch_announcement", 1, update_modified=False
	)


@frappe.whitelist(methods=["POST"])
def delete_batch(batch: str) -> None:
	"""Delete a batch with its enrollments and classes, for its instructors."""
	if not can_instruct_batch(batch):
		frappe.throw(_("You do not have permission to delete this batch."), frappe.PermissionError)
	require_existing("LMS Batch", batch)
	# nosemgrep: lms-unjustified-ignore-permissions - can_instruct_batch is the gate; a tagged Course Creator holds no delete DocPerm
	frappe.delete_doc("LMS Batch", batch, ignore_permissions=True)
