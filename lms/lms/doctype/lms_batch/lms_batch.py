# Copyright (c) 2022, Frappe and contributors
# For license information, please see license.txt

import base64
import json
from datetime import date, timedelta

import frappe
import requests
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.utils import (
	add_days,
	cint,
	format_datetime,
	get_email_address,
	get_email_addresses,
	get_time,
	getdate,
	nowdate,
)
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
from lms.lms.roles import Member
from lms.lms.student_view import batch_learners
from lms.lms.telemetry import forget_demo_batch
from lms.lms.utils import (
	delete_discussions,
	format_timezone,
	generate_slug,
	get_assignment_details,
	get_instructors,
	get_lesson_index,
	get_lesson_url,
	get_lms_route,
	get_quiz_details,
	guest_access_allowed,
	set_evaluator_by_username,
	set_instructors_by_username,
	update_payment_record,
)

# Bounds how long a Zoom call can hold the worker if the API stops responding.
# Generous because these are admin actions (create a class, read attendance),
# not page renders — a spurious timeout would break a working integration.
ZOOM_REQUEST_TIMEOUT_SECONDS = 30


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
		from lms.lms.doctype.lms_timetable_legend.lms_timetable_legend import LMSTimetableLegend

		allow_future: DF.Check
		allow_late_enrollment: DF.Check
		allow_self_enrollment: DF.Check
		amount: DF.Currency
		amount_usd: DF.Currency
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
		published: DF.Check
		seat_count: DF.Int
		show_live_class: DF.Check
		start_date: DF.Date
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
		"""A tagged Course Creator may add only assessments they administer and
		courses they author. Checked against rows ADDED vs the stored batch, so
		existing rows survive an edit made by someone else."""
		user = frappe.session.user
		member = Member(user)
		if member.is_moderator or member.is_evaluator:
			return
		if self.is_new():
			return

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

		stored_courses = set(frappe.get_all("Batch Course", filters={"parent": self.name}, pluck="course"))
		added_courses = {row.course for row in self.courses if row.course not in stored_courses}
		self._validate_added_courses(added_courses, user)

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

	def _validate_added_courses(self, added_courses, user):
		if not added_courses:
			return

		authored = courses_authored_by(user, added_courses)
		unauthorised = added_courses - authored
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
		recipients=get_email_addresses(instructor.name for instructor in instructors),
		bcc=students,
		subject=subject,
		template=template,
		args=args,
	)
	frappe.db.set_value("LMS Batch", batch.name, "notification_sent", 1)


def send_system_notification_for_published_batch(batch):
	students = frappe.get_all("User", {"enabled": 1}, pluck="name")
	instructors = frappe.get_all("Course Instructor", {"parent": batch.name}, pluck="instructor")
	instructor_name = frappe.db.get_value("User", instructors[0], "full_name")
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
			"from_user": instructors[0] if instructors else None,
			"type": "Alert",
			"link": get_lms_route(f"batches/{batch.name}"),
		}
	)
	make_notification_logs(notification, students)
	frappe.db.set_value("LMS Batch", batch.name, "notification_sent", 1)


@frappe.whitelist(methods=["POST"])
def create_live_class(
	batch_name: str,
	zoom_account: str,
	title: str,
	duration: int,
	date: str,
	time: str,
	timezone: str,
	auto_recording: str,
	description: str = None,
):
	# Checked before any Zoom call, or an unauthorised request still burns a
	# real meeting that the later save() only orphans.
	check_can_schedule_live_class(batch_name)
	if not zoom_account:
		frappe.throw(_("Please select a Zoom account for this batch."))

	from lms.lms.doctype.lms_live_class.lms_live_class import (
		check_class_can_use_account,
		get_live_class_calendar,
	)

	check_class_can_use_account("LMS Zoom Settings", zoom_account, batch_name)
	# Also before the Zoom call: the class cannot be saved without a calendar, and
	# a meeting made first would be left on the Zoom account with no class for it.
	get_live_class_calendar("Zoom")

	payload = {
		"topic": title,
		"start_time": format_datetime(f"{date} {time}", "yyyy-MM-ddTHH:mm:ssZ"),
		"duration": duration,
		"agenda": description,
		"timezone": timezone,
		"settings": {
			"private_meeting": True,
			"auto_recording": "none" if auto_recording == "No Recording" else auto_recording.lower(),
		},
	}
	headers = {
		"Authorization": "Bearer " + authenticate(zoom_account),
		"content-type": "application/json",
	}
	response = requests.post(
		"https://api.zoom.us/v2/users/me/meetings",
		headers=headers,
		data=json.dumps(payload),
		timeout=ZOOM_REQUEST_TIMEOUT_SECONDS,
	)

	if response.status_code == 201:
		data = json.loads(response.text)
		payload.update(
			{
				"doctype": "LMS Live Class",
				"start_url": data.get("start_url"),
				"join_url": data.get("join_url"),
				"meeting_id": data.get("id"),
				"uuid": data.get("uuid"),
				"title": title,
				"host": frappe.session.user,
				"date": date,
				"time": time,
				"batch_name": batch_name,
				"password": data.get("password"),
				"description": description,
				"auto_recording": auto_recording,
				"zoom_account": zoom_account,
			}
		)
		class_details = frappe.get_doc(payload)
		class_details.flags.conferencing_account_checked = True
		try:
			class_details.save()
		except Exception:
			# The meeting already exists on Zoom; without its class nothing points at it.
			delete_zoom_meeting(data.get("id"), headers)
			raise
		return class_details
	else:
		frappe.throw(_("Error creating live class. Please try again. {0}").format(response.text))


def delete_zoom_meeting(meeting_id, headers):
	"""Best effort: the save's own error is the one to report, not this one. Logged
	deferred, because that error rolls back the request and an Error Log written in
	it would go with it."""
	try:
		response = requests.delete(
			f"https://api.zoom.us/v2/meetings/{meeting_id}",
			headers=headers,
			timeout=ZOOM_REQUEST_TIMEOUT_SECONDS,
		)
		if response.ok:
			return
		detail = f"Zoom answered {response.status_code}: {response.text}"
	except Exception:
		detail = frappe.get_traceback()
	frappe.log_error(
		title=f"Could not delete orphaned Zoom meeting {meeting_id}", message=detail, defer_insert=True
	)


@frappe.whitelist(methods=["POST"])
def create_google_meet_live_class(
	batch_name: str,
	google_meet_account: str,
	title: str,
	duration: int,
	date: str,
	time: str,
	timezone: str,
	description: str = None,
):
	check_can_schedule_live_class(batch_name)
	if not google_meet_account:
		frappe.throw(_("Please select a Google Meet account for this batch."))

	from lms.lms.doctype.lms_live_class.lms_live_class import (
		check_class_can_use_account,
		get_live_class_calendar,
	)

	check_class_can_use_account("LMS Google Meet Settings", google_meet_account, batch_name)
	google_meet_settings = frappe.get_doc("LMS Google Meet Settings", google_meet_account)
	if not google_meet_settings.enabled:
		frappe.throw(_("Please enable the Google Meet account to use this feature."))

	# The same check as the Zoom path: a calendar that is set, authorised, and
	# pushes to Google, before anything is made.
	get_live_class_calendar("Google Meet", google_meet_account)

	class_details = frappe.get_doc(
		{
			"doctype": "LMS Live Class",
			"title": title,
			"host": frappe.session.user,
			"date": date,
			"time": time,
			"duration": duration,
			"timezone": timezone,
			"description": description,
			"batch_name": batch_name,
			"conferencing_provider": "Google Meet",
			"google_meet_account": google_meet_account,
		}
	)
	class_details.flags.conferencing_account_checked = True
	class_details.save()
	return class_details


def check_can_schedule_live_class(batch_name):
	if not can_run_live_classes(batch_name):
		frappe.throw(
			_("Only the batch's editors and live class conductors can schedule live classes."),
			frappe.PermissionError,
		)
	if not frappe.has_permission("LMS Live Class", "create"):
		frappe.throw(
			_("You do not have permission to create a live class for this batch."), frappe.PermissionError
		)


def authenticate(zoom_account):
	zoom = frappe.get_doc("LMS Zoom Settings", zoom_account)
	if not zoom.enabled:
		frappe.throw(_("Please enable the zoom account to use this feature."))

	authenticate_url = (
		f"https://zoom.us/oauth/token?grant_type=account_credentials&account_id={zoom.account_id}"
	)

	headers = {
		"Authorization": "Basic "
		+ base64.b64encode(
			bytes(
				zoom.client_id + ":" + zoom.get_password(fieldname="client_secret", raise_exception=False),
				encoding="utf8",
			)
		).decode()
	}
	response = requests.request(
		"POST", authenticate_url, headers=headers, timeout=ZOOM_REQUEST_TIMEOUT_SECONDS
	)
	return response.json()["access_token"]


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


@frappe.whitelist()
def get_batch_timetable(batch: str):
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


def send_batch_start_reminder():
	batches = frappe.get_all(
		"LMS Batch",
		{"start_date": add_days(nowdate(), 1), "published": 1},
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
		students = frappe.get_all(
			"LMS Batch Enrollment", filters=batch_learners(batch.name), fields=["member", "member_name"]
		)
		for student in students:
			send_mail(batch, student)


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
		# A new batch has no People yet; creation stays governed by the DocPerm grant.
		# Graders and conductors read the batch; only editors change it.
		if doc.is_new():
			return True
		if ptype == "delete":
			return owns("LMS Batch", doc.name, user=user)
		return can_instruct_batch(doc.name, user=user)

	if can_author_batch(doc.name, user=user):
		return True

	is_enrolled = frappe.db.exists("LMS Batch Enrollment", {"batch": doc.name, "member": user})
	if is_enrolled:
		return True

	is_batch_published = frappe.db.get_value("LMS Batch", doc.name, "published")
	if is_batch_published:
		return True

	return False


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
