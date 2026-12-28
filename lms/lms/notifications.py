"""The caller's notifications for the bell."""

import frappe

from lms.lms.learner_methods import allow_learners
from lms.lms.users.public import hide_user_emails


# Called without params (GET); `filters` is optional, so it stays dual.
@allow_learners
@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_notifications(filters: dict | None = None) -> list[dict]:
	"""The caller's latest 50 notifications, `filters` taking only `read`; senders by username."""
	filters = frappe._dict(filters or {})
	# Always scoped to the session user. No IDOR surface; only an optional read flag from the client is honoured.
	query_filters = {"for_user": frappe.session.user}
	if "read" in filters:
		query_filters["read"] = 1 if filters.read else 0

	notifications = frappe.get_all(
		"Notification Log",
		filters=query_filters,
		fields=["name", "subject", "from_user", "link", "read", "creation", "type"],
		order_by="creation desc",
		limit_page_length=50,
	)

	# Batch-fetch sender details in a single query instead of one per row.
	sender_names = list({n.from_user for n in notifications if n.from_user})
	senders = {}
	if sender_names:
		for sender in frappe.get_all(
			"User",
			filters={"name": ["in", sender_names]},
			fields=["name", "full_name", "user_image", "username"],
		):
			senders[sender.pop("name")] = sender

	for notification in notifications:
		notification["from_user_details"] = senders.get(notification.from_user, {})

	return hide_user_emails(notifications, "from_user")


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_unread_notification_count() -> int:
	"""How many of the caller's notifications are unread."""
	return frappe.db.count("Notification Log", {"for_user": frappe.session.user, "read": 0})
