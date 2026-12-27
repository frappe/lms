"""Telling people about a reply."""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.desk.notifications import extract_mentions
from frappe.model.document import Document
from frappe.utils import escape_html, get_fullname

from lms.lms.discussions.access import REFERENCE_DOCTYPES, can_participate, get_topic
from lms.lms.lessons.outline import get_lesson_index, get_lesson_url
from lms.lms.student_view import batch_learners
from lms.lms.utils import get_lms_route

MAX_MENTIONS_PER_REPLY = 10


def notify_participants(reply: str) -> None:
	"""Background job: the reply's Alert and Mention notifications."""
	if not frappe.db.exists("Discussion Reply", reply):
		return
	doc = frappe.get_doc("Discussion Reply", reply)
	topic = get_topic(doc.topic)
	if not topic or topic.reference_doctype not in REFERENCE_DOCTYPES:
		return
	ReplyNotifier(doc, topic).send()


class ReplyNotifier:
	"""What one reply tells the people of its lesson or batch."""

	def __init__(self, reply: Document, topic: frappe._dict) -> None:
		self.reply = reply
		self.topic = topic
		self.is_lesson = topic.reference_doctype == "Course Lesson"
		if self.is_lesson:
			self.course = frappe.db.get_value("Course Lesson", topic.reference_docname, "course")
			self.place = frappe.db.get_value("LMS Course", self.course, "title")
			self.link = get_lesson_url(self.course, get_lesson_index(topic.reference_docname))
		else:
			self.place = frappe.db.get_value("LMS Batch", topic.reference_docname, "title")
			self.link = get_lms_route(f"batches/{topic.reference_docname}#discussions")

	def send(self) -> None:
		self.notify_followers()
		mentions = self.mentioned_participants()
		if mentions:
			self.notify_mentioned(mentions)

	def notification(self, subject: str, kind: str) -> frappe._dict:
		return frappe._dict(
			subject=subject,
			email_content=self.reply.reply,
			document_type=self.topic.reference_doctype,
			document_name=self.topic.reference_docname,
			from_user=self.reply.owner,
			type=kind,
			link=self.link,
		)

	def notify_followers(self) -> None:
		"""Lessons: the topic's author and the course's instructors. Batches: its instructors and learners."""
		doctype = "LMS Course" if self.is_lesson else "LMS Batch"
		parent = self.course if self.is_lesson else self.topic.reference_docname
		users = set(
			frappe.get_all("Course Instructor", {"parenttype": doctype, "parent": parent}, pluck="instructor")
		)
		if self.is_lesson:
			users.add(self.topic.owner)
		place = (self.topic.reference_doctype, self.topic.reference_docname)
		users = {user for user in users if can_participate(*place, user)}
		if self.is_lesson:
			# Titles are stored as typed; the subject is rendered as HTML.
			subject = _("New reply on the topic {0} in course {1}").format(
				escape_html(self.topic.title), escape_html(self.place or "")
			)
		else:
			users |= set(
				frappe.get_all("LMS Batch Enrollment", filters=batch_learners(parent), pluck="member")
			)
			subject = _("New comment in batch {0}").format(escape_html(self.place or ""))
		users.discard(self.reply.owner)
		if users:
			make_notification_logs(self.notification(subject, "Alert"), list(users))

	def mentioned_participants(self) -> list[str]:
		"""Mentions carry usernames. Only participants who accept mentions, up to a cap."""
		usernames = list(dict.fromkeys(extract_mentions(self.reply.reply)))[:MAX_MENTIONS_PER_REPLY]
		if not usernames:
			return []
		users = frappe.get_all(
			"User", {"username": ("in", usernames), "enabled": 1, "allowed_in_mentions": 1}, pluck="name"
		)
		return [
			user
			for user in users
			if user != self.reply.owner
			and can_participate(self.topic.reference_doctype, self.topic.reference_docname, user)
		]

	def notify_mentioned(self, users: list[str]) -> None:
		"""Frappe mails each Mention log to users whose Notification Settings ask for it."""
		where = self.topic.title if self.is_lesson else self.place
		subject = _("{0} mentioned you in a comment in {1}").format(
			frappe.bold(get_fullname(self.reply.owner)), frappe.bold(escape_html(where or ""))
		)
		make_notification_logs(self.notification(subject, "Mention"), users)
