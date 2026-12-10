"""What a learner told the tutor about their role and their work, kept for a week so the next
course does not ask again.

People take compliance courses back to back, and each lesson with Lumi opened with the same
questions about their job. Their answer is kept on the enrollment it was given in, and any of
their courses reads the newest one. Only their work is kept this way: what they said about a
topic, such as something they saw happen, stays in that topic's course."""

import frappe
from frappe.utils import add_days, now_datetime

# Counted from the last lesson that used it: every lesson that does keeps it for a week more.
REMEMBERED_FOR_DAYS = 7
MAX_LENGTH = 400


def recall(member: str) -> str | None:
	"""What this learner last said about their work, if they said it within the week."""
	kept = frappe.get_all(
		"LMS Enrollment",
		filters={
			"member": member,
			"learner_about_on": (">", add_days(now_datetime(), -REMEMBERED_FOR_DAYS)),
		},
		pluck="learner_about",
		order_by="learner_about_on desc",
		limit=1,
	)
	return (kept[0] or "").strip() or None if kept else None


def remember(enrollment: str, about: str | None) -> None:
	"""Keep what they said in this course, or carry what an earlier course kept for a week more."""
	member = frappe.db.get_value("LMS Enrollment", enrollment, "member")
	text = " ".join((about or "").split())[:MAX_LENGTH] or recall(member)
	if text:
		frappe.db.set_value(
			"LMS Enrollment",
			enrollment,
			{"learner_about": text, "learner_about_on": now_datetime()},
			update_modified=False,
		)
