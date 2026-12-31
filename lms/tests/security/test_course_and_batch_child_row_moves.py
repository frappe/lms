# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""A row of a course, batch, chapter, lesson or coupon leaves it only with someone who may
write it, whether the row is saved through another parent or on its own."""

import frappe
import frappe.client

from lms.lms.api import update_chapter_index, update_lesson_index
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.authored_content_actors import GATE, registered_validate_hooks

PARENTS = ("LMS Course", "LMS Batch", "Course Chapter", "Course Lesson", "LMS Coupon")
# The table a save of each parent is tried with.
TABLES = {
	"LMS Course": "instructors",
	"LMS Batch": "instructors",
	"Course Chapter": "lessons",
	"LMS Coupon": "applicable_items",
}


class TestCourseAndBatchChildRowMoves(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"cbr-a-{cls.hash}@example.com", "Ann", "Author", ["Course Creator"])
		cls.other = cls._create_user(f"cbr-o-{cls.hash}@example.com", "Otto", "Other", ["Course Creator"])
		cls._require_no_moderators(cls.author.name, cls.other.name)
		cls.own = cls._content(cls.author)
		cls.foreign = cls._content(cls.other)

	@classmethod
	def _content(cls, user) -> dict[str, str]:
		"""One of each parent, taught and owned by `user`."""
		tag = f"{user.first_name} {cls.hash}"
		course = cls._create_course(title=f"Rows Course {tag}", instructor=user.name).name
		chapter = cls._create_chapter(f"Rows Chapter {tag}", course).name
		cls._create_chapter_reference(course, chapter)
		lesson = cls._create_lesson(f"Rows Lesson {tag}", chapter, course).name
		cls._create_lesson_reference(chapter, lesson)
		batch = cls._create_batch(course, instructor=user.name, title=f"Rows Batch {tag}", evaluator=None)
		coupon = frappe.get_doc(
			{
				"doctype": "LMS Coupon",
				"code": f"ROWS{user.first_name}{cls.hash}",
				"discount_type": "Percentage",
				"percentage_discount": 10,
				"applicable_items": [{"reference_doctype": "LMS Course", "reference_name": course}],
			}
		).insert()
		return {
			"LMS Course": course,
			"LMS Batch": batch.name,
			"Course Chapter": chapter,
			"Course Lesson": lesson,
			"LMS Coupon": coupon.name,
		}

	def _foreign_row(self, doctype):
		return frappe.get_doc(doctype, self.foreign[doctype]).get(TABLES[doctype])[0]

	def _assert_row_stays(self, doctype, row):
		self.assertEqual(frappe.db.get_value(row.doctype, row.name, "parent"), self.foreign[doctype])

	def test_a_parent_save_cannot_take_a_row_of_another_users_record(self):
		for doctype, table in TABLES.items():
			with self.subTest(doctype=doctype):
				row = self._foreign_row(doctype)
				payload = frappe.get_doc(doctype, self.own[doctype]).as_dict()
				payload[table].append({**row.as_dict(), "parent": self.own[doctype], "idx": 9})
				frappe.set_user(self.author.name)
				self.assertTrue(frappe.has_permission(doctype, "write", doc=self.own[doctype]))
				try:
					frappe.client.save(payload)
				except frappe.PermissionError:
					# Newer Frappe saves a copy of the row instead.
					pass
				self._assert_row_stays(doctype, row)

	def test_a_row_saved_on_its_own_cannot_leave_another_users_record(self):
		for doctype in TABLES:
			with self.subTest(doctype=doctype):
				row = self._foreign_row(doctype)
				frappe.set_user(self.author.name)
				with self.assertRaises(frappe.PermissionError):
					frappe.client.save({**row.as_dict(), "parent": self.own[doctype]})
				self._assert_row_stays(doctype, row)

	def test_an_author_still_saves_and_reorders_the_rows_of_their_own_records(self):
		for doctype, table in TABLES.items():
			with self.subTest(doctype=doctype):
				frappe.set_user("Administrator")
				before = len(frappe.get_doc(doctype, self.own[doctype]).get(table))
				frappe.set_user(self.author.name)
				doc = frappe.get_doc(doctype, self.own[doctype])
				added = {
					"instructors": {"instructor": self.other.name},
					"lessons": {"lesson": self.foreign["Course Lesson"]},
					"applicable_items": {
						"reference_doctype": "LMS Batch",
						"reference_name": self.own["LMS Batch"],
					},
				}[table]
				doc.append(table, added)
				doc.save()

				payload = frappe.get_doc(doctype, doc.name).as_dict()
				payload[table].reverse()
				for idx, row in enumerate(payload[table], start=1):
					row.idx = idx
				frappe.client.save(payload)
				self.assertEqual(len(frappe.get_doc(doctype, doc.name).get(table)), before + 1)

	def test_an_author_still_saves_a_lesson_and_moves_it_and_its_chapter(self):
		course, chapter, lesson = (self.own[key] for key in ("LMS Course", "Course Chapter", "Course Lesson"))
		second = self._create_chapter(f"Rows Second {self.hash}", course).name
		self._create_chapter_reference(course, second, idx=2)
		frappe.db.set_value("Course Lesson", lesson, "owner", self.author.name)

		frappe.set_user(self.author.name)
		doc = frappe.get_doc("Course Lesson", lesson)
		doc.title = "Rows Retitled"
		doc.save()
		update_lesson_index(lesson, chapter, second, 0)
		update_chapter_index(second, course, 0)

		self.assertEqual(frappe.db.get_value("Course Lesson", lesson, "chapter"), second)
		self.assertEqual(
			frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter", order_by="idx"),
			[second, chapter],
		)

	def test_every_child_table_of_these_doctypes_is_registered(self):
		for parent in PARENTS:
			self.assertIn(GATE, registered_validate_hooks(parent), parent)
			for field in frappe.get_meta(parent).get_table_fields():
				with self.subTest(parent=parent, table=field.fieldname):
					self.assertIn(GATE, registered_validate_hooks(field.options))
