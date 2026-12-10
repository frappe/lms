# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Lesson and batch discussions, kept in Frappe's Discussion Topic and Discussion Reply.

Learners hold no DocPerm on either doctype (REST would hand them every author's `owner`),
so they read and post through the methods here; the permission hooks below answer for them.
"""

from typing import TypedDict

import frappe
from frappe import _, realtime
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.desk.notifications import extract_mentions
from frappe.model.document import Document
from frappe.utils import escape_html, get_fullname
from frappe.website.doctype.discussion_reply.discussion_reply import DiscussionReply
from frappe.website.doctype.discussion_topic.discussion_topic import DiscussionTopic
from pypika import functions as fn
from pypika.terms import LiteralValue

from lms.lms.access.batch import authored_batch_condition, can_author_batch, taught_by
from lms.lms.access.course import can_author_course, render_condition
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.learner_access import can_read, get_readable_list
from lms.lms.lessons.outline import get_lesson_index, get_lesson_url
from lms.lms.roles import STAFF_ROLES, Member
from lms.lms.utils import get_lms_route

REFERENCE_DOCTYPES = ("Course Lesson", "LMS Batch")
MAX_MENTIONS_PER_REPLY = 10
# Sent to the topic's doc room with the topic name only; clients refetch through get_replies.
REPLY_EVENT = "lms_discussion_reply"


class Author(TypedDict):
	username: str
	full_name: str
	user_image: str | None


class Topic(TypedDict):
	name: str
	title: str
	creation: str
	reply_count: int
	user: Author | None


class Reply(TypedDict):
	name: str
	reply: str
	creation: str
	modified: str
	is_own: bool
	user: Author | None


class LMSDiscussionTopic(DiscussionTopic):
	def validate(self) -> None:
		if not self.is_new() and (
			self.has_value_changed("reference_doctype") or self.has_value_changed("reference_docname")
		):
			frappe.throw(_("A discussion cannot move to another lesson or batch."), frappe.PermissionError)
		check_can_participate(self.reference_doctype, self.reference_docname)


class LMSDiscussionReply(DiscussionReply):
	def validate(self) -> None:
		# Released frappe skips JSON-shaped HTML, and replies are mailed out as written.
		self.reply = sanitize_rich_text(self.reply)
		# Released frappe's DiscussionReply has no validate.
		if hasattr(super(), "validate"):
			super().validate()
		topic = get_topic(self.topic)
		check_can_participate(
			topic.reference_doctype if topic else None, topic.reference_docname if topic else None
		)

	# Frappe's own hooks broadcast every reply, with author emails, to the website room.
	def on_update(self) -> None:
		self.publish_change()

	def after_insert(self) -> None:
		frappe.enqueue(notify_participants, reply=self.name, enqueue_after_commit=True)

	def after_delete(self) -> None:
		self.publish_change()

	def publish_change(self) -> None:
		frappe.publish_realtime(
			REPLY_EVENT,
			{"topic": self.topic},
			doctype="Discussion Topic",
			docname=self.topic,
			after_commit=True,
		)


def get_topic(topic: str | None) -> frappe._dict | None:
	if not isinstance(topic, str) or not topic:
		return None
	return frappe.db.get_value(
		"Discussion Topic",
		topic,
		["name", "title", "owner", "reference_doctype", "reference_docname"],
		as_dict=True,
	)


def can_participate(
	reference_doctype: str | None, reference_docname: str | None, user: str | None = None
) -> bool:
	"""Learners enrolled in the lesson's course or in the batch, and the people who run it."""
	user = user or frappe.session.user
	if user == "Guest" or not isinstance(reference_docname, str) or not reference_docname:
		return False
	if reference_doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", reference_docname, "course")
		return bool(course) and bool(
			frappe.db.exists("LMS Enrollment", {"course": course, "member": user})
			or can_author_course(course, user=user)
		)
	if reference_doctype == "LMS Batch":
		return bool(frappe.db.exists("LMS Batch", reference_docname)) and bool(
			frappe.db.exists("LMS Batch Enrollment", {"batch": reference_docname, "member": user})
			or can_author_batch(reference_docname, user=user)
		)
	return False


def check_can_participate(reference_doctype: str | None, reference_docname: str | None) -> None:
	if reference_doctype not in REFERENCE_DOCTYPES:
		frappe.throw(_("Discussions belong to a lesson or a batch."), frappe.PermissionError)
	if not can_participate(reference_doctype, reference_docname):
		frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)


def has_permission(doc: Document, ptype: str | None = None, user: str | None = None) -> bool:
	"""Participants read and post; authors change their own; Moderators everything."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True
	topic = doc if doc.doctype == "Discussion Topic" else get_topic(doc.topic)
	if not topic or not can_participate(topic.reference_doctype, topic.reference_docname, user):
		return False
	return ptype not in ("write", "delete") or doc.owner == user


def add_discussion_indexes() -> None:
	"""Frappe ships no index on the columns the Discussion permission queries filter on.
	After migrate, as these are Frappe's doctypes; add_index skips an index that exists."""
	frappe.db.add_index("Discussion Reply", ["topic"])
	frappe.db.add_index("Discussion Topic", ["reference_doctype", "reference_docname"])


def get_topic_query_conditions(user: str | None = None, **kwargs) -> str:
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""
	return render_condition(participant_topics_condition(frappe.qb.DocType("Discussion Topic"), user))


def get_reply_query_conditions(user: str | None = None, **kwargs) -> str:
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""
	topic = frappe.qb.DocType("Discussion Topic")
	topics = frappe.qb.from_(topic).select(topic.name).where(participant_topics_condition(topic, user))
	return render_condition(frappe.qb.DocType("Discussion Reply").topic.isin(topics))


def participant_topics_condition(topic, user: str):
	"""SQL counterpart of :func:`can_participate`.
	shortcut: a course owner counts without the LMS Instructor role can_author_course asks for."""
	member = LiteralValue(frappe.db.escape(user))
	lesson = frappe.qb.DocType("Course Lesson")
	course = frappe.qb.DocType("LMS Course")
	enrollment = frappe.qb.DocType("LMS Enrollment")
	batch = frappe.qb.DocType("LMS Batch")
	batch_enrollment = frappe.qb.DocType("LMS Batch Enrollment")

	enrolled_courses = (
		frappe.qb.from_(enrollment).select(enrollment.course).where(enrollment.member == member)
	)
	owned_courses = frappe.qb.from_(course).select(course.name).where(course.owner == member)
	lessons = (
		frappe.qb.from_(lesson)
		.select(lesson.name)
		.where(
			lesson.course.isin(enrolled_courses)
			| lesson.course.isin(taught_by("LMS Course", user))
			| lesson.course.isin(owned_courses)
		)
	)
	enrolled_batches = (
		frappe.qb.from_(batch_enrollment)
		.select(batch_enrollment.batch)
		.where(batch_enrollment.member == member)
	)
	batches = (
		frappe.qb.from_(batch)
		.select(batch.name)
		.where(batch.name.isin(enrolled_batches) | authored_batch_condition(batch.name, user))
	)
	return ((topic.reference_doctype == "Course Lesson") & topic.reference_docname.isin(lessons)) | (
		(topic.reference_doctype == "LMS Batch") & topic.reference_docname.isin(batches)
	)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_topics(doctype: str, docname: str) -> list[Topic]:
	"""The questions under a lesson or batch, newest first, with their answer counts. For its participants."""
	check_can_participate(doctype, docname)
	topics = get_readable_list(
		"Discussion Topic",
		filters={"reference_doctype": doctype, "reference_docname": docname},
		fields=["name", "title", "owner", "creation"],
		order_by="creation desc",
		limit_page_length=0,
	)
	counts = get_reply_counts([topic.name for topic in topics])
	authors = get_authors({topic.owner for topic in topics})
	# The first reply is the question itself.
	return [
		{
			"name": topic.name,
			"title": topic.title,
			"creation": topic.creation,
			"reply_count": max(counts.get(topic.name, 0) - 1, 0),
			"user": authors.get(topic.owner),
		}
		for topic in topics
	]


def get_reply_counts(topics: list[str]) -> dict[str, int]:
	if not topics:
		return {}
	reply = frappe.qb.DocType("Discussion Reply")
	rows = (
		frappe.qb.from_(reply)
		.select(reply.topic, fn.Count(reply.name))
		.where(reply.topic.isin(topics))
		.groupby(reply.topic)
		.run()
	)
	return dict(rows)


@frappe.whitelist(methods=["POST"])
def open_thread(doctype: str, docname: str) -> dict[str, str]:
	"""The one discussion of a lesson or batch shown as a single thread, started on first open."""
	check_can_participate(doctype, docname)
	filters = {"reference_doctype": doctype, "reference_docname": docname}
	topic = frappe.db.get_value("Discussion Topic", filters, order_by="creation asc")
	if not topic:
		doc = frappe.get_doc({"doctype": "Discussion Topic", "title": docname, **filters})
		# nosemgrep: lms-unjustified-ignore-permissions - check_can_participate above and in validate; learners hold no DocPerm on discussions
		topic = doc.insert(ignore_permissions=True).name
	return {"name": topic}


@frappe.whitelist(methods=["POST"])
def create_topic(doctype: str, docname: str, title: str, reply: str) -> str:
	"""Ask a question under a lesson or batch: a titled topic and its first reply. For its participants."""
	if not title.strip():
		frappe.throw(_("Title cannot be empty."))
	doc = frappe.get_doc(
		{
			"doctype": "Discussion Topic",
			"reference_doctype": doctype,
			"reference_docname": docname,
			"title": title,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - validate checks the caller takes part; learners hold no DocPerm on discussions
	doc.insert(ignore_permissions=True)
	post_reply(doc.name, reply)
	return doc.name


@frappe.whitelist(methods=["POST"])
def post_reply(topic: str, reply: str) -> str:
	"""Reply in a discussion. For its participants."""
	doc = frappe.get_doc({"doctype": "Discussion Reply", "topic": topic, "reply": reply})
	# nosemgrep: lms-unjustified-ignore-permissions - validate checks the caller takes part; learners hold no DocPerm on discussions
	return doc.insert(ignore_permissions=True).name


@frappe.whitelist(methods=["POST"])
def edit_reply(name: str, reply: str) -> None:
	"""Change the text of your own reply; Moderators change any."""
	doc = get_own_reply(name)
	doc.reply = reply
	# nosemgrep: lms-unjustified-ignore-permissions - get_own_reply is the gate
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def delete_reply(name: str) -> None:
	"""Delete your own reply; Moderators delete any."""
	get_own_reply(name)
	# nosemgrep: lms-unjustified-ignore-permissions - get_own_reply is the gate
	frappe.delete_doc("Discussion Reply", name, ignore_permissions=True)


def get_own_reply(name: str) -> LMSDiscussionReply:
	doc = frappe.get_doc("Discussion Reply", name)
	if not has_permission(doc, "write"):
		frappe.throw(_("You can change only your own replies."), frappe.PermissionError)
	return doc


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_replies(topic: str) -> list[Reply]:
	"""A discussion's replies, oldest first. For its participants."""
	if not frappe.db.exists("Discussion Topic", topic) or not can_read("Discussion Topic", topic):
		frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)
	replies = get_readable_list(
		"Discussion Reply",
		filters={"topic": topic},
		fields=["name", "owner", "creation", "modified", "reply"],
		order_by="creation asc",
		limit_page_length=0,
	)
	authors = get_authors({reply.owner for reply in replies})
	return [
		{
			"name": reply.name,
			"reply": reply.reply,
			"creation": reply.creation,
			"modified": reply.modified,
			"is_own": reply.owner == frappe.session.user,
			"user": authors.get(reply.owner),
		}
		for reply in replies
	]


def get_authors(users: set[str]) -> dict[str, Author]:
	if not users:
		return {}
	rows = frappe.get_all(
		"User", {"name": ("in", list(users))}, ["name", "username", "full_name", "user_image"]
	)
	return {row.pop("name"): row for row in rows}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_mentionable_people(doctype: str, docname: str) -> dict[str, Author]:
	"""Who a reply under the lesson or batch may mention, keyed by username. For its staff."""
	frappe.only_for(STAFF_ROLES)
	check_can_participate(doctype, docname)
	if doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", docname, "course")
		members = frappe.get_all("LMS Enrollment", {"course": course}, pluck="member")
		staff = get_people("LMS Course", course)
	else:
		members = frappe.get_all("LMS Batch Enrollment", {"batch": docname}, pluck="member")
		staff = get_people("LMS Batch", docname)
	people = set(members) | {user for user in staff if can_participate(doctype, docname, user)}
	people -= set(frappe.STANDARD_USERS)
	users = frappe.get_all(
		"User", {"name": ("in", list(people)), "enabled": 1}, ["username", "full_name", "user_image"]
	)
	return {user.username: user for user in users if user.username}


def get_people(doctype: str, name: str) -> set[str]:
	"""Its owner and everyone in its People."""
	assigned = frappe.get_all("LMS Role Assignment", {"parenttype": doctype, "parent": name}, pluck="member")
	instructors = frappe.get_all(
		"Course Instructor", {"parenttype": doctype, "parent": name}, pluck="instructor"
	)
	return {frappe.db.get_value(doctype, name, "owner"), *assigned, *instructors}


# Not allow_guest like Frappe's: no guest-facing LMS page joins a document's room.
@frappe.whitelist(methods=["GET"])
def can_join_room(doctype: str, name: str | None = None, ptype: str = "read") -> bool:
	"""frappe.realtime.has_permission, which also lets a topic's participants, who hold no
	DocPerm, into its room. Learners join no doctype room."""
	# email-ids: a doctype room's `list_update` names whoever saved each row by user ID.
	if not name and Member().is_learner_only:
		frappe.throw(_("Learners cannot follow a whole doctype."), frappe.PermissionError)
	if doctype != "Discussion Topic" or ptype != "read" or not isinstance(name, str):
		return realtime.has_permission(doctype, name, ptype)
	if not frappe.db.exists(doctype, name) or not can_read(doctype, name):
		frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)
	return True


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
			# Titles are stored as typed; the subject is rendered as HTML.
			subject = _("New reply on the topic {0} in course {1}").format(
				escape_html(self.topic.title), escape_html(self.place or "")
			)
		else:
			from lms.lms.student_view import batch_learners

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
