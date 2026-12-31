# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""Only a lesson's or batch's participants start its discussions and hear of the replies."""

import frappe

from lms.lms.test_helpers import BaseTestUtils


class TestDiscussionParticipants(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.learner, cls.outsider = (
			cls._create_user(f"dp-{label}-{hash}@example.com", "Dp", label, ["LMS Student"]).name
			for label in ("learner", "outsider")
		)
		cls.instructor = cls._create_user(f"dp-ins-{hash}@example.com", "Dp", "Ins", ["Course Creator"]).name
		cls.evaluator = cls._create_user(f"dp-eva-{hash}@example.com", "Dp", "Eva", ["Batch Evaluator"]).name
		cls.other_staff = cls._create_user(
			f"dp-staff-{hash}@example.com", "Dp", "Staff", ["Course Creator", "Batch Evaluator"]
		).name
		cls._create_evaluator(cls.evaluator)
		cls.course = cls._create_course(title=f"DP Course {hash}", instructor=cls.instructor).name
		chapter = cls._create_chapter(f"DP Chapter {hash}", cls.course).name
		cls._create_chapter_reference(cls.course, chapter)
		cls.lesson = cls._create_lesson(f"DP Lesson {hash}", chapter, cls.course).name
		cls._create_lesson_reference(chapter, cls.lesson)
		cls.batch = cls._create_batch(
			cls.course, instructor=cls.instructor, title=f"DP Batch {hash}", evaluator=cls.evaluator
		).name
		cls._create_enrollment(cls.learner, cls.course)
		cls._create_batch_enrollment(cls.learner, cls.batch)

	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def _start_topic(self, user, doctype, name):
		frappe.set_user(user)
		return frappe.get_doc(
			{
				"doctype": "Discussion Topic",
				"title": "A question",
				"reference_doctype": doctype,
				"reference_docname": name,
			}
		).insert()

	def test_only_participants_start_a_topic(self):
		for doctype, name in (("Course Lesson", self.lesson), ("LMS Batch", self.batch)):
			for user in (self.learner, self.instructor):
				with self.subTest(doctype=doctype, user=user):
					self.assertTrue(self._start_topic(user, doctype, name).name)
			with self.subTest(doctype=doctype), self.assertRaises(frappe.PermissionError):
				self._start_topic(self.outsider, doctype, name)

	def test_a_topics_author_hears_of_replies_only_while_enrolled(self):
		topic = self._start_topic(self.learner, "Course Lesson", self.lesson)

		def told():
			frappe.set_user(self.instructor)
			frappe.get_doc({"doctype": "Discussion Reply", "topic": topic.name, "reply": "Hi"}).insert()
			return frappe.db.count(
				"Notification Log", {"for_user": self.learner, "document_name": self.lesson}
			)

		self.assertEqual(told(), 1)
		frappe.db.delete("LMS Enrollment", {"member": self.learner, "course": self.course})
		self.assertEqual(told(), 1)

	def test_only_those_who_can_read_a_topic_reply_to_it(self):
		frappe.db.set_value("LMS Batch", self.batch, "published", 0)
		for doctype, name in (("Course Lesson", self.lesson), ("LMS Batch", self.batch)):
			topic = self._start_topic(self.learner, doctype, name).name

			def reply(user, topic=topic):
				frappe.set_user(user)
				return frappe.get_doc({"doctype": "Discussion Reply", "topic": topic, "reply": "Hi"}).insert()

			for user in (self.learner, self.instructor, "Administrator"):
				with self.subTest(doctype=doctype, user=user):
					self.assertTrue(reply(user).name)
			for user in (self.outsider, self.other_staff):
				with self.subTest(doctype=doctype, user=user), self.assertRaises(frappe.ValidationError):
					reply(user)
