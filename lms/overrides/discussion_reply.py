import frappe
from frappe import _, realtime
from frappe.website.doctype.discussion_reply.discussion_reply import DiscussionReply

from lms.lms.utils import can_access_topic

REPLY_EVENT = "lms_discussion_reply"
# A room of its own, which can_join_room checks.
DISCUSSION_ROOM = "LMS Discussion"


class LMSDiscussionReply(DiscussionReply):
	"""Tells only the people who can read a topic that its replies changed."""

	def on_update(self) -> None:
		self.publish_change()

	def after_insert(self) -> None:
		"""on_update follows and publishes."""

	def after_delete(self) -> None:
		self.publish_change()

	def publish_change(self) -> None:
		frappe.publish_realtime(
			REPLY_EVENT,
			{"topic": self.topic},
			doctype=DISCUSSION_ROOM,
			docname=self.topic,
			after_commit=True,
		)


# nosemgrep: security.guest-whitelisted-method - overrides frappe.realtime.has_permission, which guests call too; every room is checked
@frappe.whitelist(allow_guest=True)
def can_join_room(doctype: str, name: str | None = None, ptype: str = "read") -> bool:
	"""frappe.realtime.has_permission, plus the room of a discussion for those who can read it."""
	if doctype != DISCUSSION_ROOM:
		return realtime.has_permission(doctype, name, ptype)
	topic = isinstance(name, str) and frappe.db.get_value(
		"Discussion Topic", name, ["reference_doctype", "reference_docname"], as_dict=True
	)
	if not topic or not can_access_topic(topic.reference_doctype, topic.reference_docname):
		frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)
	return True
