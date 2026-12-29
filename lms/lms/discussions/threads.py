# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Lesson and batch discussions, kept in Frappe's Discussion Topic and Discussion Reply.

Learners hold no DocPerm on either doctype (REST would hand them every author's `owner`),
so they read and post through the methods here; the permission hooks below answer for them.
"""

from typing import TypedDict

import frappe
from frappe import _, realtime
from frappe.rate_limiter import rate_limit
from frappe.website.doctype.discussion_reply.discussion_reply import DiscussionReply
from frappe.website.doctype.discussion_topic.discussion_topic import DiscussionTopic
from pypika import functions as fn

from lms.lms.access.batch import is_batch_staff
from lms.lms.access.course import can_edit_course
from lms.lms.discussions import images
from lms.lms.discussions.access import (
	can_participate,
	check_can_participate,
	get_topic,
	has_permission,
)
from lms.lms.discussions.notify import notify_participants
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.learner_access import can_read, get_readable_list
from lms.lms.learner_methods import allow_learners
from lms.lms.private_media import restore_private_media_links, rewrite_private_media_links
from lms.lms.roles import STAFF_ROLES, Member

# Sent to the topic's DISCUSSION_ROOM with the topic name only; clients refetch through get_replies.
REPLY_EVENT = "lms_discussion_reply"
# Not "Discussion Topic": Frappe sends that room each staff Comment on the topic, with their email.
DISCUSSION_ROOM = "LMS Discussion"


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


# Counted when a post is saved, not per endpoint: Frappe's own submit_discussion posts too.
@rate_limit(limit=20, seconds=60 * 60, user_based=True)
def count_discussion_topic() -> None:
	"""Refuse a user's 21st topic in an hour."""


@rate_limit(limit=120, seconds=60 * 60, user_based=True)
def count_discussion_reply() -> None:
	"""Refuse a user's 121st reply in an hour."""


class LMSDiscussionTopic(DiscussionTopic):
	def before_insert(self) -> None:
		# Opening a lesson starts its single thread; the learner posted nothing.
		if not self.flags.single_thread:
			count_discussion_topic()

	def validate(self) -> None:
		if not self.is_new() and (
			self.has_value_changed("reference_doctype") or self.has_value_changed("reference_docname")
		):
			frappe.throw(_("A discussion cannot move to another lesson or batch."), frappe.PermissionError)
		if not (self.title or "").strip():
			frappe.throw(_("Title cannot be empty."))
		check_can_participate(self.reference_doctype, self.reference_docname)


class LMSDiscussionReply(DiscussionReply):
	def before_insert(self) -> None:
		count_discussion_reply()

	def validate(self) -> None:
		# Released frappe skips JSON-shaped HTML, and replies are mailed out as written.
		self.reply = sanitize_rich_text(restore_private_media_links(self.reply, images.ENDPOINT))
		# Released frappe's DiscussionReply has no validate.
		if hasattr(super(), "validate"):
			super().validate()
		if not self.is_new() and self.has_value_changed("topic"):
			frappe.throw(_("A reply cannot move to another discussion."), frappe.PermissionError)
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
			doctype=DISCUSSION_ROOM,
			docname=self.topic,
			after_commit=True,
		)


@allow_learners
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


@allow_learners
@frappe.whitelist(methods=["POST"])
def open_thread(doctype: str, docname: str) -> dict[str, str]:
	"""The one discussion of a lesson or batch shown as a single thread, started on first open."""
	check_can_participate(doctype, docname)
	filters = {"reference_doctype": doctype, "reference_docname": docname}
	topic = frappe.db.get_value("Discussion Topic", filters, order_by="creation asc")
	if not topic:
		# One participant starts it; the next one's locking read sees it.
		frappe.db.get_value(doctype, docname, "name", for_update=True)
		topic = frappe.db.get_value("Discussion Topic", filters, order_by="creation asc", for_update=True)
	if not topic:
		doc = frappe.get_doc({"doctype": "Discussion Topic", "title": docname, **filters})
		doc.flags.single_thread = True
		# nosemgrep: lms-unjustified-ignore-permissions - check_can_participate above and in validate; learners hold no DocPerm on discussions
		topic = doc.insert(ignore_permissions=True).name
	return {"name": topic}


@allow_learners
@frappe.whitelist(methods=["POST"])
def create_topic(doctype: str, docname: str, title: str, reply: str) -> str:
	"""Ask a question under a lesson or batch: a titled topic and its first reply. For its participants."""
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


@allow_learners
@frappe.whitelist(methods=["POST"])
def post_reply(topic: str, reply: str) -> str:
	"""Reply in a discussion. For its participants."""
	doc = frappe.get_doc({"doctype": "Discussion Reply", "topic": topic, "reply": reply})
	# nosemgrep: lms-unjustified-ignore-permissions - validate checks the caller takes part; learners hold no DocPerm on discussions
	return doc.insert(ignore_permissions=True).name


@allow_learners
@frappe.whitelist(methods=["POST"])
def edit_reply(name: str, reply: str) -> None:
	"""Change the text of your own reply; Moderators change any."""
	doc = get_own_reply(name)
	doc.reply = reply
	# nosemgrep: lms-unjustified-ignore-permissions - get_own_reply is the gate
	doc.save(ignore_permissions=True)


@allow_learners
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


@allow_learners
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
			"reply": rewrite_private_media_links(reply.reply, images.ENDPOINT),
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


MAX_MENTIONABLE = 500
MENTION_FIELDS = ["username", "full_name", "user_image"]


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_mentionable_people(doctype: str, docname: str, txt: str = "") -> dict[str, Author]:
	"""Who a reply under the lesson or batch may mention, keyed by username, matching `txt` and
	at most MAX_MENTIONABLE learners. For those who run it; other staff, who may only be
	enrolled, get nobody."""
	frappe.only_for(STAFF_ROLES)
	check_can_participate(doctype, docname)
	if doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", docname, "course")
		if not can_edit_course(course):
			return {}
		enrollments, enrolled, staff = "LMS Enrollment", {"course": course}, get_people("LMS Course", course)
	else:
		if not is_batch_staff(docname):
			return {}
		enrollments, enrolled, staff = (
			"LMS Batch Enrollment",
			{"batch": docname},
			get_people("LMS Batch", docname),
		)
	staff = {user for user in staff if user and can_participate(doctype, docname, user)}
	match = {"full_name": ["like", f"%{txt}%"], "username": ["like", f"%{txt}%"]} if txt else None
	usable = {"enabled": 1, "username": ["is", "set"], "name": ["not in", frappe.STANDARD_USERS]}
	users = [
		*frappe.get_all(
			"User", {**usable, "name": ["in", list(staff) or [""]]}, MENTION_FIELDS, or_filters=match
		),
		*frappe.get_all(
			enrollments,
			{**enrolled, **{f"member.{key}": value for key, value in usable.items()}},
			[f"member.{field} as {field}" for field in MENTION_FIELDS],
			or_filters={f"member.{key}": value for key, value in match.items()} if match else None,
			order_by="member.full_name asc",
			distinct=True,
			limit=MAX_MENTIONABLE,
		),
	]
	return {user.username: user for user in users}


def get_people(doctype: str, name: str) -> set[str]:
	"""Its owner and everyone in its People."""
	assigned = frappe.get_all("LMS Role Assignment", {"parenttype": doctype, "parent": name}, pluck="member")
	instructors = frappe.get_all(
		"Course Instructor", {"parenttype": doctype, "parent": name}, pluck="instructor"
	)
	return {frappe.db.get_value(doctype, name, "owner"), *assigned, *instructors}


# Not allow_guest like Frappe's: no guest-facing LMS page joins a document's room.
@allow_learners
@frappe.whitelist(methods=["GET"])
def can_join_room(doctype: str, name: str | None = None, ptype: str = "read") -> bool:
	"""frappe.realtime.has_permission, which also lets a topic's participants, who hold no
	DocPerm, into its room. Learners join no doctype room, and of the LMS staff only Moderators
	join one whose rows LMS limits: its `list_update` names every row saved, the caller's or not."""
	# email-ids: a doctype room's `list_update` names whoever saved each row by user ID.
	if not name and (
		Member().is_learner_only
		or (
			Member().is_staff
			and not Member().is_moderator
			and doctype in frappe.get_hooks("permission_query_conditions", app_name="lms")
		)
	):
		frappe.throw(_("You cannot follow every record of this type."), frappe.PermissionError)
	if doctype != DISCUSSION_ROOM:
		return realtime.has_permission(doctype, name, ptype)
	if not frappe.db.exists("Discussion Topic", name) or not can_read("Discussion Topic", name):
		frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)
	return True
