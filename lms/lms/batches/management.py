"""Scheduling a batch's live class and deleting a batch."""

from typing import TypedDict

import frappe
from frappe import _

from lms.lms.access.authored import owns
from lms.lms.doctype.lms_batch.lms_batch import LiveClassDetails
from lms.lms.utils import require_existing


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


@frappe.whitelist(methods=["POST"])
def delete_batch(batch: str) -> None:
	"""Delete a batch with its enrollments and classes, for its owner or a Moderator."""
	if not owns("LMS Batch", batch):
		frappe.throw(_("You do not have permission to delete this batch."), frappe.PermissionError)
	require_existing("LMS Batch", batch)
	frappe.delete_doc("LMS Batch", batch)
