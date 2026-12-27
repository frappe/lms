import hashlib

import frappe
from frappe import _
from frappe.utils import get_email_addresses

from lms.lms.access.batch import is_batch_staff
from lms.lms.doctype.lms_batch.lms_batch import get_batch_members
from lms.lms.learner_methods import allow_learners
from lms.lms.users.public import hide_user_emails


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_announcements(batch: str) -> list[dict]:
	"""A batch's announcements, newest first, for its learners and staff."""
	is_batch_student = frappe.db.exists(
		"LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user}
	)
	if not (is_batch_student or is_batch_staff(batch)):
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
	staff = {user for user in senders if is_batch_staff(batch, user=user)}
	communications = [row for row in communications if row.user in staff]

	for communication in communications:
		communication.image = frappe.get_cached_value("User", communication.pop("user"), "user_image")

	return hide_user_emails(communications, "sender", "recipients", "cc")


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


def _send_batch_announcement(batch: str, subject: str, content: str, sender: str) -> None:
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
