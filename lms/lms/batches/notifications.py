from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.utils import add_days, format_date, get_email_address, get_email_addresses, nowdate

from lms.lms.schedule_utils import format_timezone
from lms.lms.student_view import batch_learners
from lms.lms.users.public import get_instructors
from lms.lms.utils import get_lms_route

if TYPE_CHECKING:
	from lms.lms.doctype.lms_batch.lms_batch import LMSBatch

EVALUATION_REMINDER_DAYS = 10


def send_notification_for_published_batch(batch: str) -> None:
	send_notification = frappe.db.get_single_value("LMS Settings", "send_notification_for_published_batches")
	if not send_notification or not frappe.db.exists("LMS Batch", batch):
		return

	# As it is now, not when queued, and one job at a time: the batch may have been unpublished since.
	batch = frappe.get_doc("LMS Batch", batch, for_update=True)
	if not batch.published or batch.notification_sent:
		return

	if send_notification == "Email":
		send_email_notification_for_published_batch(batch)
	else:
		send_system_notification_for_published_batch(batch)


def send_email_notification_for_published_batch(batch: "LMSBatch") -> None:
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


def send_system_notification_for_published_batch(batch: "LMSBatch") -> None:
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


def send_mail(batch: str, student: frappe._dict) -> None:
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
		header=[_("Batch Start Reminder: {0}").format(batch.title), "orange"],
	)


def send_evaluation_deadline_reminder() -> None:
	"""Daily: remind the learners of published batches whose last day to schedule an evaluation
	is at most ten days away, so a batch missed on one day is reminded on the next. One batch
	failing leaves the others, and a re-run reminds nobody twice."""
	batches = frappe.get_all(
		"LMS Batch",
		{
			"evaluation": 1,
			"evaluation_end_date": ("between", [nowdate(), add_days(nowdate(), EVALUATION_REMINDER_DAYS)]),
			"published": 1,
			"evaluation_reminder_sent": 0,
		},
		["name", "title", "evaluation_end_date"],
	)

	for batch in batches:
		frappe.db.savepoint("evaluation_deadline_reminder")
		try:
			for student in learners_awaiting_evaluation(batch.name):
				send_evaluation_deadline_mail(batch, student)
			frappe.db.set_value("LMS Batch", batch.name, "evaluation_reminder_sent", 1, update_modified=False)
		except Exception:
			frappe.db.rollback(save_point="evaluation_deadline_reminder")
			frappe.log_error(title=f"Could not remind the learners of batch {batch.name} to get evaluated")


def learners_awaiting_evaluation(batch: str) -> list[frappe._dict]:
	"""The learners of the batch with a course that they have not passed or got a certificate for.
	A batch without courses has nothing to schedule."""
	students = frappe.get_all(
		"LMS Batch Enrollment", filters=batch_learners(batch), fields=["member", "member_name"]
	)
	courses = set(frappe.get_all("Batch Course", {"parent": batch}, pluck="course"))
	if not students or not courses:
		return []

	members = [student.member for student in students]
	done: dict[str, set[str]] = {}
	for certificate in frappe.get_all(
		"LMS Certificate",
		{"member": ("in", members)},
		["member", "course", "batch_name"],
		or_filters={"course": ("in", list(courses)), "batch_name": batch},
	):
		# A certificate without a course is for the batch as a whole.
		passed = {certificate.course} if certificate.course else courses
		done.setdefault(certificate.member, set()).update(passed)
	for evaluation in frappe.get_all(
		"LMS Certificate Evaluation",
		{"member": ("in", members), "course": ("in", list(courses)), "batch_name": batch, "status": "Pass"},
		["member", "course"],
	):
		done.setdefault(evaluation.member, set()).add(evaluation.course)
	return [student for student in students if not courses <= done.get(student.member, set())]


def send_evaluation_deadline_mail(batch: frappe._dict, student: frappe._dict) -> None:
	frappe.sendmail(
		recipients=get_email_address(student.member),
		subject=_("Schedule your evaluation for {0} by {1}").format(
			batch.title, format_date(batch.evaluation_end_date, "medium")
		),
		template="evaluation_deadline_reminder",
		args={
			"student_name": student.member_name,
			"title": batch.title,
			"name": batch.name,
			"evaluation_end_date": batch.evaluation_end_date,
		},
		header=[_("Evaluation Reminder: {0}").format(batch.title), "orange"],
	)
