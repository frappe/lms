"""What a learner told the tutor about their role and their work, kept until a week after their
last lesson so the next course does not ask again.

People take compliance courses back to back, and each lesson with Lumi opened with the same
questions about their job. Their answer is kept on the enrollment it was given in, and any of
their courses reads the newest one. Only their work is kept this way: what they said about a
topic, such as something they saw happen, stays in that topic's course."""

import datetime

import frappe
from frappe.utils import add_days, get_datetime, now_datetime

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


def still_remembered(since: datetime.datetime | str | None) -> bool:
	"""Whether something kept at `since` is within the week."""
	return bool(since) and get_datetime(since) > add_days(now_datetime(), -REMEMBERED_FOR_DAYS)


def forget_expired() -> None:
	"""Daily: delete what learners told Lumi when their last lesson was over a week ago, so the
	promise on the lesson page holds for what is stored, not only for what Lumi is shown."""
	cutoff = add_days(now_datetime(), -REMEMBERED_FOR_DAYS)
	enrollment = frappe.qb.DocType("LMS Enrollment")
	(
		frappe.qb.update(enrollment)
		.set(enrollment.learner_about, None)
		.set(enrollment.learner_about_on, None)
		.where(enrollment.learner_about.isnotnull())
		.where(enrollment.learner_about_on.isnull() | (enrollment.learner_about_on < cutoff))
	).run()
	(
		frappe.qb.update(enrollment)
		.set(enrollment.learner_situations, None)
		.set(enrollment.learner_situations_on, None)
		.where(enrollment.learner_situations.isnotnull())
		.where(enrollment.learner_situations_on.isnull() | (enrollment.learner_situations_on < cutoff))
	).run()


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
