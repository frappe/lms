# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""A discussion's replies are announced only to the people who can read it."""

from unittest.mock import patch

import frappe
from frappe.realtime import get_website_room

from lms.lms.test_helpers import BaseTestUtils
from lms.overrides.discussion_reply import DISCUSSION_ROOM, REPLY_EVENT, can_join_room


class TestDiscussionRealtime(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.learner, cls.outsider = (
			cls._create_user(f"dr-{label}-{hash}@example.com", "Dr", label, ["LMS Student"]).name
			for label in ("learner", "outsider")
		)
		instructor = cls._create_user(f"dr-instr-{hash}@example.com", "Dr", "Instr", ["Course Creator"]).name
		course = cls._create_course(title=f"DR Course {hash}", instructor=instructor).name
		chapter = cls._create_chapter(f"DR Chapter {hash}", course).name
		lesson = cls._create_lesson(f"DR Lesson {hash}", chapter, course).name
		cls._create_enrollment(cls.learner, course)
		cls.topic = (
			frappe.get_doc(
				{
					"doctype": "Discussion Topic",
					"title": "A question",
					"reference_doctype": "Course Lesson",
					"reference_docname": lesson,
				}
			)
			.insert()
			.name
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_reply_is_announced_by_topic_name_to_the_topics_room(self):
		frappe.set_user(self.learner)
		reply = frappe.get_doc({"doctype": "Discussion Reply", "topic": self.topic, "reply": "<p>Hi</p>"})

		def edit():
			reply.reply = "<p>Hello</p>"
			reply.save()

		for change in (reply.insert, edit, reply.delete):
			with self.subTest(change=change.__name__), patch("frappe.publish_realtime") as publish:
				change()
				replies = [call for call in publish.call_args_list if call.args[:1] == (REPLY_EVENT,)]
				self.assertEqual(
					[(call.args[1], call.kwargs["doctype"], call.kwargs["docname"]) for call in replies],
					[({"topic": self.topic}, DISCUSSION_ROOM, self.topic)],
				)
				self.assertFalse(
					[call for call in publish.call_args_list if call.kwargs.get("room") == get_website_room()]
				)

	def test_only_the_topics_readers_join_its_room(self):
		frappe.set_user(self.learner)
		self.assertTrue(can_join_room(DISCUSSION_ROOM, self.topic))
		for user in (self.outsider, "Guest"):
			frappe.set_user(user)
			for name in (self.topic, "missing-topic", ""):
				with self.subTest(user=user, name=name), self.assertRaises(frappe.PermissionError):
					can_join_room(DISCUSSION_ROOM, name)

	def test_other_rooms_keep_frappes_check(self):
		frappe.set_user(self.outsider)
		self.assertTrue(can_join_room("User", self.outsider))
		with self.assertRaises(frappe.PermissionError):
			can_join_room("User", self.learner)

	def test_sockets_ask_the_lms_check(self):
		self.assertEqual(
			frappe.get_hooks("override_whitelisted_methods")["frappe.realtime.can_subscribe_doc"][-1],
			"lms.overrides.discussion_reply.can_join_room",
		)
