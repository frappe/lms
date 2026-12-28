"""Opening a live class and listing a batch's classes."""

import frappe
from frappe import _

from lms.lms.access.batch import can_run_live_classes
from lms.lms.learner_access import get_readable_list
from lms.lms.learner_methods import allow_learners


@frappe.whitelist(methods=["GET"])
def start_live_class(live_class: str) -> None:
	"""Open a class as its host: redirects those who run the batch's live classes to its start link."""
	details = frappe.db.get_value(
		"LMS Live Class", live_class, ["batch_name", "start_url", "join_url"], as_dict=True
	)
	if not details or not can_run_live_classes(details.batch_name):
		frappe.throw(_("You cannot start this live class."), frappe.PermissionError)
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = details.start_url or details.join_url


LIVE_CLASS_LIST_FIELDS = (
	"name",
	"title",
	"description",
	"date",
	"time",
	"duration",
	"attendees",
	"join_url",
	"conferencing_provider",
	"batch_name",
	"invite_status",
)


@allow_learners
@frappe.whitelist(methods=["POST"])
def get_batch_live_classes(filters: dict) -> list[dict]:
	"""The classes of `filters["batch_name"]` the caller may read, for the batch's Classes tab
	and schedule. Takes `filters` because the page lists them with createListResource."""
	batch = (filters or {}).get("batch_name")
	if not isinstance(batch, str):
		frappe.throw(_("Batch must be a string."))
	return get_readable_list(
		"LMS Live Class",
		filters={"batch_name": batch},
		fields=list(LIVE_CLASS_LIST_FIELDS),
		order_by="date asc, time asc",
	)
