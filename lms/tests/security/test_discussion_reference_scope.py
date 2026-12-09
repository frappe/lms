# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""Only lessons and batches carry discussions. A topic or reply filed under any
other record is closed to everyone, staff included."""

import frappe

from lms.lms.discussion import can_participate, get_topics
from lms.lms.test_helpers import BaseTestUtils


class TestDiscussionReferenceScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.moderator = cls._create_user(f"drs-mod-{hash}@example.com", "Mo", "Derator", ["Moderator"]).name
		cls.student = cls._create_user(f"drs-stud-{hash}@example.com", "St", "Udent", ["LMS Student"]).name
		instructor = cls._create_user(f"drs-instr-{hash}@example.com", "In", "Str", ["Course Creator"]).name
		cls.course = cls._create_course(title=f"Reference Course {hash}", instructor=instructor).name
		chapter = cls._create_chapter(f"Chapter {hash}", cls.course).name
		cls.lesson = cls._create_lesson(f"Lesson {hash}", chapter, cls.course).name
		cls._create_enrollment(cls.student, cls.course)
		cls.course_topic = cls._topic("LMS Course", cls.course)
		cls.lesson_topic = cls._topic("Course Lesson", cls.lesson)

	@classmethod
	def _topic(cls, doctype, docname):
		# Written raw: a topic under any other record no longer saves, but older sites hold some.
		topic = frappe.get_doc(
			{
				"doctype": "Discussion Topic",
				"title": docname,
				"reference_doctype": doctype,
				"reference_docname": docname,
			}
		)
		topic.name = frappe.generate_hash(length=10)
		topic.db_insert()
		return topic.name

	def _reply(self, topic):
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		return frappe.get_doc({"doctype": "Discussion Reply", "topic": topic, "reply": "A reply"}).insert(
			ignore_permissions=True
		)

	def test_a_topic_under_any_other_record_is_closed(self):
		for user in (self.moderator, self.student):
			with self.subTest(user=user):
				frappe.set_user(user)
				self.assertFalse(can_participate("LMS Course", self.course))
				with self.assertRaises(frappe.PermissionError):
					get_topics("LMS Course", self.course)
				with self.assertRaises(frappe.PermissionError):
					# nosemgrep: lms-unjustified-ignore-permissions - the controller must refuse it even past DocPerms; that is what is measured
					frappe.get_doc(
						{
							"doctype": "Discussion Topic",
							"title": "Elsewhere",
							"reference_doctype": "LMS Course",
							"reference_docname": self.course,
						}
					).insert(ignore_permissions=True)

	def test_a_reply_under_any_other_record_is_refused(self):
		for user in (self.moderator, self.student):
			with self.subTest(user=user):
				frappe.set_user(user)
				with self.assertRaises(frappe.PermissionError):
					self._reply(self.course_topic)

	def test_a_reply_under_a_lesson_still_posts(self):
		frappe.set_user(self.student)
		self.assertTrue(can_participate("Course Lesson", self.lesson))
		self.assertEqual(self._reply(self.lesson_topic).topic, self.lesson_topic)
