# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from html import escape
from unittest.mock import MagicMock, patch
from urllib.parse import quote

import frappe
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.realtime import get_website_room
from frappe.website.doctype.discussion_topic.discussion_topic import submit_discussion

from lms.lms.discussions import images, notify
from lms.lms.discussions import threads as discussion
from lms.lms.discussions.access import get_topic
from lms.lms.discussions.notify import ReplyNotifier
from lms.lms.learner_access import can_read, get_readable_list
from lms.lms.private_media import restore_private_media_links
from lms.tests.test_helpers import BaseTestUtils, released_frappe_sanitizer

JSON_SHAPED_XSS = '{"a":"<img src=x onerror=alert(1)>"}'


def mention(user):
	username = frappe.db.get_value("User", user, "username")
	return f'<span class="mention" data-id="{username}">@{username}</span>'


class TestDiscussionParticipants(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.teacher = cls._create_user(f"dp-teach-{hash}@example.com", "Dp", "Teach", ["LMS Instructor"]).name
		cls.other_creator = cls._create_user(f"dp-cc-{hash}@example.com", "Dp", "Cc", ["LMS Instructor"]).name
		cls.evaluator = cls._create_user(f"dp-eval-{hash}@example.com", "Dp", "Eval", ["LMS Evaluator"]).name
		cls.learner = cls._create_user(f"dp-learn-{hash}@example.com", "Dp", "Learn", ["LMS Student"]).name
		cls.outsider = cls._create_user(f"dp-out-{hash}@example.com", "Dp", "Out", ["LMS Student"]).name
		cls._require_no_moderators(cls.teacher, cls.other_creator, cls.evaluator, cls.learner, cls.outsider)

		cls.course = course = cls._create_course(f"Participants {hash}", instructor=cls.teacher).name
		chapter = cls._create_chapter(f"Participants {hash} chapter", course).name
		cls.lesson = cls._create_lesson(f"Participants {hash} lesson", chapter, course).name
		cls._create_enrollment(cls.learner, course)
		cls.batch = cls._create_batch(
			course, instructor=cls.teacher, title=f"Participants {hash}", evaluator=None
		).name
		cls._create_batch_enrollment(cls.learner, cls.batch)

	def test_a_reply_image_reaches_the_other_participants_only(self):
		frappe.set_user(self.learner)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		file = frappe.get_doc(
			{"doctype": "File", "file_name": f"{self.lesson}.txt", "content": "x", "is_private": 1}
		).insert(ignore_permissions=True)
		topic = discussion.create_topic(
			"Course Lesson", self.lesson, "A question", f'<p><img src="{file.file_url}"></p>'
		)
		frappe.set_user(self.teacher)
		reply = discussion.get_replies(topic)[0]
		self.assertIn(images.ENDPOINT, reply["reply"])
		# Saved back as it was sent, the reply still holds the file's own address.
		frappe.set_user(self.learner)
		discussion.edit_reply(reply["name"], reply["reply"])
		self.assertIn(file.file_url, frappe.db.get_value("Discussion Reply", reply["name"], "reply"))

		with patch("lms.lms.doctype.course_lesson.course_lesson._serve_private_file") as served:
			self.as_user(self.teacher, images.serve_image, file.file_url)
			served.assert_called_once()
			for user in (self.outsider, self.other_creator):
				with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
					self.as_user(user, images.serve_image, file.file_url)

	def upload_as(self, user, file_name, content):
		frappe.set_user(user)
		try:
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
			return frappe.get_doc(
				{"doctype": "File", "file_name": file_name, "content": content, "is_private": 1}
			).insert(ignore_permissions=True)
		finally:
			frappe.set_user("Administrator")

	def assert_teacher_is_served(self, file_url):
		with patch("lms.lms.doctype.course_lesson.course_lesson._serve_private_file") as served:
			self.as_user(self.teacher, images.serve_image, file_url)
			served.assert_called_once()

	def test_an_image_two_people_uploaded_is_served_from_the_second_ones_reply(self):
		file_name = f"shared_{frappe.generate_hash(length=6)}.txt"
		first = self.upload_as(self.outsider, file_name, file_name)
		second = self.upload_as(self.learner, file_name, file_name)
		self.assertNotEqual(second.file_url, first.file_url)
		# Files stored before each uploader got their own copy still share an address.
		second.db_set("file_url", first.file_url)
		self.as_user(
			self.learner,
			discussion.create_topic,
			"Course Lesson",
			self.lesson,
			"Shared",
			f'<p><img src="{second.file_url}"></p>',
		)
		self.assert_teacher_is_served(second.file_url)

	def test_an_image_with_an_ampersand_in_its_name_is_served(self):
		file_url = self.upload_as(self.learner, f"Q&A_{frappe.generate_hash(length=6)}.txt", "x&").file_url
		self.assertIn("&", file_url)
		topic = self.as_user(
			self.learner,
			discussion.create_topic,
			"Course Lesson",
			self.lesson,
			"Ampersand",
			f'<p><img src="{escape(file_url)}"></p>',
		)
		html = self.as_user(self.teacher, discussion.get_replies, topic)[0]["reply"]
		self.assertIn(f'src="{images.ENDPOINT}{quote(file_url)}"', html)
		self.assert_teacher_is_served(file_url)
		self.assertIn(f'src="{escape(file_url)}"', restore_private_media_links(html, images.ENDPOINT))

	def as_user(self, user, fn, *args):
		frappe.set_user(user)
		try:
			return fn(*args)
		finally:
			frappe.set_user("Administrator")

	def ask(self, user, doctype=None, docname=None):
		return self.as_user(
			user,
			discussion.create_topic,
			doctype or "Course Lesson",
			docname or self.lesson,
			"A question",
			"<p>Why?</p>",
		)

	def test_the_hourly_limit_holds_whichever_endpoint_posts(self):
		for name in ("topic", "reply"):
			key = f"rl:lms.lms.discussions.threads.count_discussion_{name}:{self.learner}:3600"
			self.addCleanup(frappe.cache.delete, frappe.cache.make_key(key))
		post = ("Course Lesson", self.lesson, "<p>Spam</p>", "Spam")
		with patch.object(frappe.local, "request", MagicMock(), create=True):
			self.as_user(self.learner, discussion.open_thread, "Course Lesson", self.lesson)
			for _ in range(20):
				topic = self.as_user(self.learner, submit_discussion, *post)
			with self.assertRaises(frappe.RateLimitExceededError):
				self.as_user(self.learner, submit_discussion, *post)
			with self.assertRaises(frappe.RateLimitExceededError):
				self.ask(self.learner)
			for _ in range(100):
				self.as_user(self.learner, discussion.post_reply, topic, "<p>Spam</p>")
			with self.assertRaises(frappe.RateLimitExceededError):
				self.as_user(self.learner, submit_discussion, *post, topic)

	def test_a_learner_holds_no_docperm_but_reads_and_posts(self):
		for doctype in ("Discussion Topic", "Discussion Reply"):
			self.assertFalse(frappe.has_permission(doctype, "read", user=self.learner), doctype)

		topic = self.ask(self.learner)
		self.as_user(self.learner, discussion.post_reply, topic, "<p>More</p>")
		topics = self.as_user(self.learner, discussion.get_topics, "Course Lesson", self.lesson)
		replies = self.as_user(self.teacher, discussion.get_replies, topic)

		self.assertEqual([row["reply_count"] for row in topics if row["name"] == topic], [1])
		self.assertEqual([reply["is_own"] for reply in replies], [False, False])
		self.assertNotIn("owner", replies[0])
		self.assertEqual(replies[0]["user"]["full_name"], "Dp Learn")

	def test_outsiders_neither_read_nor_post(self):
		"""E-9 (topics anywhere) and E-11 (any LMS Instructor or LMS Evaluator posts)."""
		topic = self.ask(self.learner)
		for user, doctype, docname in (
			(self.outsider, "Course Lesson", self.lesson),
			(self.other_creator, "Course Lesson", self.lesson),
			(self.evaluator, "LMS Batch", self.batch),
			(self.learner, "LMS Course", self.course),
		):
			with self.subTest(user=user, doctype=doctype):
				with self.assertRaises(frappe.PermissionError):
					self.ask(user, doctype, docname)
				with self.assertRaises(frappe.PermissionError):
					self.as_user(user, discussion.get_topics, doctype, docname)
		for user in (self.outsider, self.other_creator):
			with self.assertRaises(frappe.PermissionError):
				self.as_user(user, discussion.post_reply, topic, "<p>Hi</p>")
			with self.assertRaises(frappe.PermissionError):
				self.as_user(user, discussion.get_replies, topic)

	def test_a_lesson_the_sequential_gate_locks_has_no_discussion_for_its_learner(self):
		gated = self._course_with_lessons(self.teacher, lessons=2, enforce_lesson_completion=1)
		self._create_enrollment(self.learner, gated.name)
		first, locked = gated.lessons
		self.ask(self.learner, "Course Lesson", first)
		with self.assertRaises(frappe.PermissionError):
			self.ask(self.learner, "Course Lesson", locked)
		topic = self.ask(self.teacher, "Course Lesson", locked)
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.learner, discussion.get_topics, "Course Lesson", locked)
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.learner, discussion.post_reply, topic, "<p>Hi</p>")
		frappe.set_user(self.learner)
		try:
			self.assertFalse(can_read("Discussion Topic", topic))
			self.assertNotIn(topic, get_readable_list("Discussion Topic", pluck="name"))
		finally:
			frappe.set_user("Administrator")

	def test_staff_of_the_batch_post(self):
		topic = self.ask(self.teacher, "LMS Batch", self.batch)
		self.as_user(self.learner, discussion.post_reply, topic, "<p>Thanks</p>")
		self.assertEqual(len(self.as_user(self.teacher, discussion.get_replies, topic)), 2)

	def test_only_the_author_changes_a_reply(self):
		topic = self.ask(self.learner)
		reply = self.as_user(self.teacher, discussion.post_reply, topic, "<p>Answer</p>")
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.learner, discussion.edit_reply, reply, "<p>Mine now</p>")
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.learner, discussion.delete_reply, reply)

		self.as_user(self.teacher, discussion.edit_reply, reply, "<p>Better answer</p>")
		self.assertEqual(frappe.db.get_value("Discussion Reply", reply, "reply"), "<p>Better answer</p>")
		self.as_user(self.teacher, discussion.delete_reply, reply)
		self.assertFalse(frappe.db.exists("Discussion Reply", reply))

	def test_a_topic_stays_under_its_lesson(self):
		topic = frappe.get_doc("Discussion Topic", self.ask(self.learner))
		topic.reference_docname = self.batch
		topic.reference_doctype = "LMS Batch"
		with self.assertRaises(frappe.PermissionError):
			topic.save()

	def test_a_reply_stays_in_its_topic_and_a_topic_needs_a_title(self):
		topic = self.ask(self.learner)
		other = self.ask(self.teacher, "LMS Batch", self.batch)
		reply = frappe.get_doc("Discussion Reply", {"topic": topic})
		reply.topic = other
		with self.assertRaises(frappe.PermissionError):
			reply.save()
		doc = frappe.get_doc("Discussion Topic", topic)
		doc.title = "  "
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_list_and_document_rules_agree(self):
		mine = self.ask(self.learner)
		batch_topic = self.ask(self.teacher, "LMS Batch", self.batch)
		for user, expected in (
			(self.learner, {mine, batch_topic}),
			(self.outsider, set()),
			(self.other_creator, set()),
		):
			frappe.set_user(user)
			try:
				listed = set(get_readable_list("Discussion Topic", pluck="name")) & {mine, batch_topic}
				readable = {name for name in (mine, batch_topic) if can_read("Discussion Topic", name)}
			finally:
				frappe.set_user("Administrator")
			self.assertEqual(listed, expected, user)
			self.assertEqual(readable, expected, user)

	def test_reply_changes_reach_only_the_topic_room(self):
		"""E-2: Frappe broadcast every reply, with author emails, to the website room."""
		topic = self.ask(self.learner)
		with patch("frappe.publish_realtime") as publish:
			self.as_user(self.learner, discussion.post_reply, topic, "<p>More</p>")
		calls = [call for call in publish.call_args_list if call.args[0] == discussion.REPLY_EVENT]
		self.assertEqual(
			[(call.args, call.kwargs.get("doctype"), call.kwargs.get("docname")) for call in calls],
			[((discussion.REPLY_EVENT, {"topic": topic}), discussion.DISCUSSION_ROOM, topic)],
		)
		self.assertFalse(
			[call for call in publish.call_args_list if call.kwargs.get("room") == get_website_room()]
		)

		room = discussion.DISCUSSION_ROOM
		self.assertTrue(self.as_user(self.learner, discussion.can_join_room, room, topic))
		# Frappe sends the topic's own room each staff Comment on it.
		for user, doctype in ((self.outsider, room), ("Guest", room), (self.learner, "Discussion Topic")):
			with self.assertRaises(frappe.PermissionError):
				self.as_user(user, discussion.can_join_room, doctype, topic)

	def test_only_those_who_run_the_course_list_its_learners_to_mention(self):
		self._create_enrollment(self.other_creator, self.course)
		people = self.as_user(
			self.other_creator, discussion.get_mentionable_people, "Course Lesson", self.lesson
		)
		self.assertEqual(people, {})
		people = self.as_user(self.teacher, discussion.get_mentionable_people, "Course Lesson", self.lesson)
		self.assertIn("Dp Learn", [person.full_name for person in people.values()])
		people = self.as_user(
			self.teacher, discussion.get_mentionable_people, "Course Lesson", self.lesson, "no-such-name"
		)
		self.assertEqual(people, {})

	def test_a_learner_reads_notifications_only_through_lms(self):
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"for_user": self.learner,
				"from_user": self.teacher,
				"subject": "Hi",
			}
		).insert(ignore_permissions=True)
		frappe.set_user(self.learner)
		self.assertEqual(frappe.get_list("Notification Log", pluck="name"), [])
		from lms.lms.notifications import get_notifications, get_unread_notification_count

		self.assertEqual(get_unread_notification_count(), 1)
		self.assertNotIn("from_user", get_notifications()[0])

	def test_a_json_shaped_reply_is_sanitised(self):
		"""Ticket 68647: released Frappe returns JSON-shaped strings from sanitize_html untouched."""
		topic = self.ask(self.learner)
		with released_frappe_sanitizer():
			reply = self.as_user(self.learner, discussion.post_reply, topic, JSON_SHAPED_XSS)
		stored = frappe.db.get_value("Discussion Reply", reply, "reply")
		self.assertNotIn("onerror", stored)

	def test_mentions_reach_only_participants_who_accept_them_up_to_the_cap(self):
		peer, muted = self._user("Peer"), self._user("Muted")
		frappe.db.set_value("User", muted, "allowed_in_mentions", 0)
		cap = notify.MAX_MENTIONS_PER_REPLY
		crowd = [self._user(f"Crowd {i}") for i in range(cap + 1)]
		for user in (peer, muted, *crowd):
			self._create_enrollment(user, self.course)
			if not hasattr(frappe, "website_user_methods"):
				# Frappe v16 notifies by email, which is always the user ID there.
				frappe.db.set_value("User", user, "email", user)
		topic = self.ask(self.learner)

		def notified(people):
			reply = self.as_user(
				self.learner, discussion.post_reply, topic, "".join(mention(person) for person in people)
			)
			with (
				patch.dict(frappe.conf, {"mail_login": None}),
				patch.object(EmailAccount, "find_outgoing", return_value=frappe._dict(name="Outgoing")),
				patch("frappe.sendmail") as sendmail,
			):
				notify.notify_participants(reply)
			logs = frappe.get_all(
				"Notification Log", {"type": "Mention", "for_user": ("in", people)}, pluck="for_user"
			)
			return set(logs), [call.kwargs["recipients"] for call in sendmail.call_args_list]

		users, mailed = notified([peer, muted, self.outsider, self.teacher])
		self.assertEqual(users, {peer, self.teacher})
		self.assertNotIn(frappe.db.get_value("User", self.outsider, "email"), mailed)
		self.assertEqual(notified(crowd)[0], set(crowd[:cap]))

	def test_a_notification_escapes_the_topic_title(self):
		frappe.set_user("Administrator")
		with released_frappe_sanitizer():
			topic = self.ask(self.learner)
		frappe.db.set_value("Discussion Topic", topic, "title", JSON_SHAPED_XSS)
		reply = frappe._dict(owner=self.teacher, reply="<p>hi</p>")
		with patch("lms.lms.discussions.notify.make_notification_logs") as make_logs:
			ReplyNotifier(reply, get_topic(topic)).notify_mentioned([self.learner])
		subjects = [call.args[0]["subject"] for call in make_logs.call_args_list]
		self.assertTrue(subjects)
		for subject in subjects:
			self.assertNotIn("<img", subject)


class TestDiscussionIndexes(BaseTestUtils):
	def test_the_image_check_finds_replies_by_uploader_through_an_index(self):
		"""images.get_topics_citing_upload scans the uploader's replies only, by this index."""
		self.assertTrue(frappe.db.has_index("tabDiscussion Reply", "owner_index"))
