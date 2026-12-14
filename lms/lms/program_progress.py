"""Each member's progress through a program, recounted as its courses change."""

import frappe
from frappe.utils import ceil


def get_member_progress(program: str, member: str, for_update: bool = False) -> int:
	"""Ceil of the mean progress of `member`'s enrollments in the program's courses."""
	courses = frappe.get_all(
		"LMS Program Course", {"parent": program, "parenttype": "LMS Program"}, pluck="course"
	)
	if not courses:
		return 0
	enrollments = frappe.get_all(
		"LMS Enrollment", {"member": member, "course": ["in", courses]}, pluck="name"
	)
	# Locked by primary key: a locking read sees committed progress, and takes no gap locks.
	progress = (
		frappe.db.get_values(
			"LMS Enrollment", {"name": ["in", enrollments]}, "progress", for_update=for_update, pluck=True
		)
		if enrollments
		else []
	)
	return ceil(sum(progress) / len(courses))


def queue_progress_recount(member: str) -> None:
	"""Recount `member`'s program progress after this transaction commits."""
	if frappe.db.exists("LMS Program Member", {"member": member, "parenttype": "LMS Program"}):
		# A job, not inline: this request holds its own enrollment's lock, and reading
		# another course's under lock would deadlock with that course's writer. Not
		# deduplicated: a skipped job may already have read the older progress.
		frappe.enqueue(recount_progress, member=member, enqueue_after_commit=True)


def recount_progress(member: str) -> None:
	"""Job: roll `member`'s stored course progress up into each program they belong to."""
	rows = frappe.get_all(
		"LMS Program Member",
		{"member": member, "parenttype": "LMS Program"},
		["name", "parent"],
		order_by="parent",
	)
	for row in rows:
		progress = get_member_progress(row.parent, member, for_update=True)
		frappe.db.set_value("LMS Program Member", row.name, "progress", progress, update_modified=False)


def queue_program_recount(program: str) -> None:
	"""Recount every member of `program` after this transaction commits."""
	if frappe.db.exists("LMS Program Member", {"parent": program, "parenttype": "LMS Program"}):
		# Not deduplicated, as in queue_progress_recount: a running job may have read the old courses.
		frappe.enqueue(recount_program_progress, queue="long", program=program, enqueue_after_commit=True)


def recount_program_progress(program: str) -> None:
	"""Job: roll each member's stored course progress up into `program`."""
	rows = frappe.get_all(
		"LMS Program Member",
		{"parent": program, "parenttype": "LMS Program"},
		["name", "member"],
		order_by="member",
	)
	for row in rows:
		progress = get_member_progress(program, row.member, for_update=True)
		frappe.db.set_value("LMS Program Member", row.name, "progress", progress, update_modified=False)
