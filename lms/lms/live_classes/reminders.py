"""The reminder before a live class."""

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.utils import get_email_address, nowdate

from lms.lms.student_view import batch_learners

if TYPE_CHECKING:
	from lms.lms.doctype.lms_live_class.lms_live_class import LMSLiveClass


def send_live_class_reminder() -> None:
	"""Daily: remind the learners of today's classes not reminded yet. One class failing
	leaves the others, and a re-run reminds nobody twice."""
	classes = frappe.get_all(
		"LMS Live Class",
		{"date": nowdate(), "reminder_sent": 0},
		["name", "batch_name", "title", "date", "time"],
	)
	for live_class in classes:
		try_reminding_class(live_class)


def try_reminding_class(live_class: "LMSLiveClass | frappe._dict") -> None:
	"""Remind the class's learners; a failure, such as no outgoing email account, is logged
	and leaves the class unmarked for the daily run."""
	frappe.db.savepoint("live_class_reminder")
	try:
		send_reminders_for_class(live_class)
	except Exception:
		frappe.db.rollback(save_point="live_class_reminder")
		live_class.reminder_sent = 0
		frappe.log_error(title=f"Could not remind the learners of live class {live_class.name}")


def send_reminders_for_class(live_class: "LMSLiveClass | frappe._dict") -> None:
	"""Queue the reminder for each learner of the class's batch, and mark the class reminded."""
	students = frappe.get_all(
		"LMS Batch Enrollment",
		filters=batch_learners(live_class.batch_name),
		fields=["member", "member_name"],
	)
	for student in students:
		send_mail(live_class, student)
	live_class.reminder_sent = 1
	frappe.db.set_value("LMS Live Class", live_class.name, "reminder_sent", 1, update_modified=False)


def send_mail(live_class: "LMSLiveClass | frappe._dict", student: frappe._dict) -> None:
	subject = _("Your class on {0} is today").format(live_class.title)
	template = "live_class_reminder"

	args = {
		"student_name": student.member_name,
		"title": live_class.title,
		"date": live_class.date,
		"time": live_class.time,
		"batch_name": live_class.batch_name,
	}

	frappe.sendmail(
		recipients=get_email_address(student.member),
		subject=subject,
		template=template,
		args=args,
		header=[_("Class Reminder: {0}").format(live_class.title), "orange"],
	)
