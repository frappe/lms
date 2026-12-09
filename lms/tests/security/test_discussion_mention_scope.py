# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""A discussion reply notifies only the mentioned users who take part in that course
or batch and accept mentions, up to a fixed number per reply."""

from unittest.mock import patch

import frappe
from frappe.email.doctype.email_account.email_account import EmailAccount

from lms.lms import discussion
from lms.lms.people import GRADER, LIVE_CLASS_CONDUCTOR, add_missing_rows
from lms.lms.test_helpers import BaseTestUtils


def mention(user):
	username = frappe.db.get_value("User", user, "username")
	return f'<span class="mention" data-id="{username}">@{username}</span>'


class TestDiscussionMentionScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"dms-author-{hash}@example.com", "Dms", "Author", ["Course Creator"])
		cls.poster = cls._create_user(f"dms-poster-{hash}@example.com", "Dms", "Poster", ["LMS Student"])
		cls.peer = cls._create_user(f"dms-peer-{hash}@example.com", "Dms", "Peer", ["LMS Student"])
		cls.muted = cls._create_user(f"dms-muted-{hash}@example.com", "Dms", "Muted", ["LMS Student"])
		cls.outsider = cls._create_user(f"dms-out-{hash}@example.com", "Dms", "Out", ["LMS Student"])
		frappe.db.set_value("User", cls.muted.name, "allowed_in_mentions", 0)
		cls.evaluator = cls._create_user(f"dms-eval-{hash}@example.com", "Dms", "Eval", ["Batch Evaluator"])
		cls.other_evaluator = cls._create_user(
			f"dms-oeval-{hash}@example.com", "Dms", "Oeval", ["Batch Evaluator"]
		)
		cls._create_evaluator(cls.evaluator.name)
		cls._create_evaluator(cls.other_evaluator.name)

		cls.course = cls._create_course(f"Mention Scope {hash}", instructor=cls.author.name)
		chapter = cls._create_chapter(f"Mention Scope {hash} chapter", cls.course.name)
		cls._create_chapter_reference(cls.course.name, chapter.name)
		cls.lesson = cls._create_lesson(f"Mention Scope {hash} lesson", chapter.name, cls.course.name)
		cls._create_lesson_reference(chapter.name, cls.lesson.name)
		cls.course.db_set("evaluator", cls.evaluator.name)
		for user in (cls.poster, cls.peer, cls.muted):
			cls._create_enrollment(user.name, cls.course.name)

		topic = frappe.get_doc(
			{
				"doctype": "Discussion Topic",
				"title": cls.lesson.name,
				"reference_doctype": "Course Lesson",
				"reference_docname": cls.lesson.name,
			}
		)
		topic.name = frappe.generate_hash(length=10)
		topic.db_insert()
		cls.topic = topic.name

	def reply_as(self, user, html):
		frappe.set_user(user)
		try:
			reply = discussion.post_reply(self.topic, html)
		finally:
			frappe.set_user("Administrator")
		discussion.notify_participants(reply)
		return reply

	def mentioned(self, users):
		return set(
			frappe.get_all(
				"Notification Log",
				{
					"type": "Mention",
					"document_name": self.lesson.name,
					"for_user": ("in", [user.name for user in users]),
				},
				pluck="for_user",
			)
		)

	def test_only_participants_who_accept_mentions_are_notified(self):
		self.reply_as(
			self.poster.name,
			mention(self.peer.name)
			+ mention(self.muted.name)
			+ mention(self.outsider.name)
			+ mention(self.author.name),
		)

		self.assertEqual(
			self.mentioned([self.peer, self.muted, self.outsider, self.author]),
			{self.peer.name, self.author.name},
		)

	def test_mentions_past_the_cap_are_ignored(self):
		cap = discussion.MAX_MENTIONS_PER_REPLY
		crowd = [
			self._create_user(f"dms-crowd{i}-{self.hash}@example.com", "Dms", f"Crowd{i}", ["LMS Student"])
			for i in range(cap + 2)
		]
		for user in crowd:
			self._create_enrollment(user.name, self.course.name)

		self.reply_as(self.poster.name, "".join(mention(user.name) for user in crowd))

		self.assertEqual(self.mentioned(crowd), {user.name for user in crowd[:cap]})

	def test_mention_emails_go_only_to_participants(self):
		"""E-13: mailed by Frappe's Mention log, once, whatever `mail_login` says."""
		frappe.set_user(self.poster.name)
		try:
			reply = discussion.post_reply(self.topic, mention(self.peer.name) + mention(self.outsider.name))
		finally:
			frappe.set_user("Administrator")
		# Frappe mails a Notification Log only when an outgoing account exists; a fresh site has none.
		with (
			patch.dict(frappe.conf, {"mail_login": None}),
			patch.object(EmailAccount, "find_outgoing", return_value=frappe._dict(name="Outgoing")),
			patch("frappe.sendmail") as sendmail,
		):
			discussion.notify_participants(reply)

		self.assertEqual([call.kwargs["recipients"] for call in sendmail.call_args_list], [self.peer.email])

	def test_the_courses_evaluator_is_not_mentioned_on_its_lessons(self):
		"""The course's evaluator cannot open its lessons (the lesson page shows them a
		lock and no discussion), so neither suggest nor notify them."""
		self.reply_as(self.poster.name, mention(self.evaluator.name) + mention(self.other_evaluator.name))
		self.assertEqual(self.mentioned([self.evaluator, self.other_evaluator]), set())

		people = discussion.get_mentionable_people("Course Lesson", self.lesson.name)
		self.assertNotIn(self.evaluator.username, people)

	def test_everyone_mentionable_can_open_the_discussion(self):
		"""A mention sends an email and a Notification Log linking to the discussion,
		so each person suggested must pass can_participate."""
		people = discussion.get_mentionable_people("Course Lesson", self.lesson.name)
		self.assertIn(self.peer.username, people)
		users = frappe.get_all("User", {"username": ("in", list(people))}, pluck="name")
		for user in users:
			self.assertTrue(discussion.can_participate("Course Lesson", self.lesson.name, user), user)

	def test_every_batch_grader_is_mentionable_not_just_the_default(self):
		"""The Batch Course row names one default evaluator; the other Graders and the
		live class conductors open the batch's discussion too. A Grader whose site role
		was revoked does not."""
		batch = self._create_batch(
			self.course.name,
			instructor=self.author.name,
			title=f"Mention Scope {self.hash} batch",
			evaluator=self.evaluator.name,
		)
		conductor = self._create_user(
			f"dms-conductor-{self.hash}@example.com", "Dms", "Conductor", ["Course Creator"]
		)
		batch.append("people", {"member": self.other_evaluator.name, "role": GRADER})
		batch.append("people", {"member": conductor.name, "role": LIVE_CLASS_CONDUCTOR})
		batch.save()
		revoked = self._create_user(f"dms-revoked-{self.hash}@example.com", "Dms", "Revoked", ["LMS Student"])
		add_missing_rows("LMS Batch", batch.name, [(revoked.name, GRADER)])
		self.assertEqual(batch.courses[0].evaluator, self.evaluator.name)

		people = discussion.get_mentionable_people("LMS Batch", batch.name)

		staff = {self.evaluator.username, self.other_evaluator.username, conductor.username}
		self.assertLessEqual(staff, set(people))
		self.assertNotIn(revoked.username, people)
