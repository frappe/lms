# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe
from frappe.client import set_value

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_discussion_topics


class TestDiscussionTopics(BaseTestUtils):
	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		# A Moderator may read any batch's discussions, so the batch itself
		# need not exist for this.
		self.user = self._create_user(f"topics-mod-{hash}@example.com", "Mo", "Mod", ["Moderator"]).name
		self.batch = f"batch-{hash}"

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _insert(self, doctype, **fields):
		doc = frappe.get_doc({"doctype": doctype, **fields})
		doc.name = frappe.generate_hash(length=10)
		doc.db_insert()
		return doc.name

	def test_counts_the_answers_under_each_question(self):
		answered = self._insert(
			"Discussion Topic", title="Answered", reference_doctype="LMS Batch", reference_docname=self.batch
		)
		unanswered = self._insert(
			"Discussion Topic",
			title="Unanswered",
			reference_doctype="LMS Batch",
			reference_docname=self.batch,
		)
		# The first reply is the question itself; the rest are answers.
		for text in ("The question", "First answer", "Second answer"):
			self._insert("Discussion Reply", topic=answered, reply=text)
		self._insert("Discussion Reply", topic=unanswered, reply="The question")

		frappe.set_user(self.user)
		topics = {topic.name: topic for topic in get_discussion_topics("LMS Batch", self.batch)}

		self.assertEqual(topics[answered].reply_count, 2)
		self.assertEqual(topics[unanswered].reply_count, 0)

	def test_a_started_thread_stays_in_its_lesson_or_batch(self):
		suffix = frappe.generate_hash(length=6)
		student = self._create_user(f"topics-st-{suffix}@example.com", "St", "Udent", ["LMS Student"]).name
		instructor = self._create_user(
			f"topics-in-{suffix}@example.com", "In", "Str", ["Course Creator"]
		).name
		course = self._create_course(title=f"Topics {suffix}", instructor=instructor).name
		chapter = self._create_chapter(f"Chapter {suffix}", course).name
		lesson = self._create_lesson(f"First {suffix}", chapter, course).name
		other_lesson = self._create_lesson(f"Second {suffix}", chapter, course).name

		self._create_enrollment(student, course)

		frappe.set_user(student)
		topic = frappe.get_doc(
			{
				"doctype": "Discussion Topic",
				"title": "Question",
				"reference_doctype": "Course Lesson",
				"reference_docname": lesson,
			}
		).insert()

		for change in (
			{"reference_docname": other_lesson},
			{"reference_doctype": "LMS Course", "reference_docname": course},
		):
			with self.subTest(change=change), self.assertRaises(frappe.PermissionError):
				set_value("Discussion Topic", topic.name, change)

		# An edit that leaves the lesson alone still saves.
		set_value("Discussion Topic", topic.name, {"title": "Edited", "reference_docname": lesson})
		topic.reload()
		self.assertEqual((topic.title, topic.reference_docname), ("Edited", lesson))
