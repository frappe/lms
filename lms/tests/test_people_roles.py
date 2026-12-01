# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, nowdate

from lms.lms.doctype.lms_batch.lms_batch import check_can_schedule_live_class
from lms.lms.doctype.lms_certificate.lms_certificate import authors_certificate
from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import can_evaluate
from lms.lms.people import (
	EDITOR,
	GRADER,
	LIVE_CLASS_CONDUCTOR,
	change_owner,
	get_people_details,
	is_grader,
	search_people,
)
from lms.lms.permissions import can_author_course
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0.move_instructors_and_evaluators_to_people import execute as migrate_people


def people(doc):
	return [(row.member, row.role) for row in doc.people]


class TestPeopleRoles(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		user = cls._create_user
		cls.editor = user(f"ppl-editor-{suffix}@example.com", "Eda", "Editor", ["Course Creator"]).name
		cls.owner = user(f"ppl-owner-{suffix}@example.com", "Ola", "Owner", ["Course Creator"]).name
		cls.grader = user(f"ppl-grader-{suffix}@example.com", "Gus", "Grader", ["Batch Evaluator"]).name
		cls.student = user(f"ppl-student-{suffix}@example.com", "Stu", "Dent", ["LMS Student"]).name
		cls._require_no_moderators(cls.editor, cls.owner, cls.grader, cls.student)
		cls._create_evaluator(cls.grader)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def make_course(self, **fields):
		course = frappe.new_doc("LMS Course")
		course.update(
			{
				"title": f"People Course {frappe.generate_hash(length=6)}",
				"short_introduction": "People",
				"description": "People",
				"instructors": [{"instructor": self.editor}],
				**fields,
			}
		)
		return course.insert()

	def make_batch(self, **fields):
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": f"People Batch {frappe.generate_hash(length=6)}",
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 10),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "People",
				"batch_details": "People",
				"instructors": [{"instructor": self.editor}],
				"courses": [{"course": self.make_course().name}],
				**fields,
			}
		)
		return batch.insert()

	def add(self, doc, member, role):
		doc.append("people", {"member": member, "role": role})
		doc.save()

	def can(self, doctype, name, ptype, user):
		return frappe.has_permission(doctype, ptype, name, user=user)

	def test_editors_edit_and_graders_only_read(self):
		course = self.make_course(evaluator=self.grader)
		batch = self.make_batch()
		self.add(batch, self.grader, GRADER)
		for doctype, name in (("LMS Course", course.name), ("LMS Batch", batch.name)):
			with self.subTest(doctype=doctype):
				self.assertTrue(self.can(doctype, name, "write", self.editor))
				self.assertFalse(self.can(doctype, name, "write", self.grader))
		self.assertTrue(self.can("LMS Batch", batch.name, "read", self.grader))

	def test_only_evaluators_grade(self):
		course = self.make_course(evaluator=self.grader)
		self.assertEqual(people(course), [(self.editor, EDITOR), (self.grader, GRADER)])
		self.assertTrue(can_evaluate(self.grader, self.student, course.name))
		self.assertFalse(can_evaluate(self.editor, self.student, course.name))
		with self.assertRaises(frappe.ValidationError):
			self.add(course, self.editor, GRADER)

		frappe.set_user(self.editor)
		submission = frappe.get_doc(
			{"doctype": "LMS Assignment Submission", "member": self.student, "status": "Pass"}
		)
		with self.assertRaises(frappe.PermissionError):
			submission.enforce_grading_permission()

	def test_a_grader_who_loses_the_evaluator_role_stops_grading(self):
		course = self.make_course(evaluator=self.grader)
		frappe.db.delete("Has Role", {"parent": self.grader, "role": "Batch Evaluator"})
		frappe.clear_cache(user=self.grader)
		self.assertFalse(is_grader(self.grader, course.name))

	def test_the_owner_edits_and_deletes_but_neither_grades_nor_certifies(self):
		frappe.set_user(self.owner)
		course = self.make_course()
		frappe.set_user("Administrator")
		self.assertNotIn(self.owner, [member for member, _ in people(course)])
		self.assertTrue(can_author_course(course.name, user=self.owner))
		self.assertTrue(self.can("LMS Course", course.name, "delete", self.owner))
		self.assertFalse(self.can("LMS Course", course.name, "delete", self.editor))
		self.assertFalse(authors_certificate(course.name, None, self.owner))
		self.assertTrue(authors_certificate(course.name, None, self.editor))

		frappe.db.delete("Has Role", {"parent": self.owner, "role": "Course Creator"})
		frappe.clear_cache(user=self.owner)
		self.assertFalse(can_author_course(course.name, user=self.owner))
		self.assertFalse(self.can("LMS Course", course.name, "delete", self.owner))

	def test_a_system_manager_creates_a_course_and_teaches_it(self):
		manager = self._create_user(
			f"ppl-sm-{frappe.generate_hash(length=6)}@example.com", "Sys", "Man", ["System Manager"]
		).name
		frappe.set_user(manager)
		self.assertEqual(people(self.make_course(instructors=[])), [(manager, EDITOR)])

	def test_the_old_fields_cannot_make_a_student_an_editor(self):
		course = self.make_course()
		with self.assertRaises(frappe.ValidationError):
			frappe.client.set_value("LMS Course", course.name, "instructors", [{"instructor": self.student}])

	def test_only_the_owner_hands_over_and_only_to_an_eligible_owner(self):
		frappe.set_user(self.owner)
		course = self.make_course()
		frappe.set_user(self.editor)
		with self.assertRaises(frappe.PermissionError):
			change_owner("LMS Course", course.name, self.editor)
		frappe.set_user(self.owner)
		with self.assertRaises(frappe.ValidationError):
			change_owner("LMS Course", course.name, self.grader)
		change_owner("LMS Course", course.name, self.editor)
		self.assertEqual(frappe.db.get_value("LMS Course", course.name, "owner"), self.editor)

		frappe.set_user("Administrator")
		batch = self.make_batch()
		with self.assertRaises(frappe.ValidationError):
			change_owner("LMS Batch", batch.name, self.editor)
		change_owner("LMS Batch", batch.name, self.grader)

	def test_people_details_list_the_roles_each_person_may_hold(self):
		manager = self._create_user(
			f"ppl-sm-{frappe.generate_hash(length=6)}@example.com", "Sys", "Man", ["System Manager"]
		).name
		details = {
			row.name: row.eligible_roles for row in get_people_details([self.editor, self.grader, manager])
		}
		self.assertEqual(details[self.editor], [EDITOR, LIVE_CLASS_CONDUCTOR])
		self.assertEqual(details[self.grader], [GRADER, LIVE_CLASS_CONDUCTOR])
		self.assertEqual(details[manager], [EDITOR, GRADER, LIVE_CLASS_CONDUCTOR])

	def test_the_pickers_find_system_managers_and_refuse_learners(self):
		manager = self._create_user(
			f"ppl-sm-{frappe.generate_hash(length=6)}@example.com", "Sys", "Man", ["System Manager"]
		).name
		frappe.set_user(self.editor)
		for doctype, role in (("LMS Course", EDITOR), ("LMS Course", GRADER), ("LMS Batch", "owner")):
			with self.subTest(doctype=doctype, role=role):
				self.assertEqual([row.name for row in search_people(doctype, role, txt=manager)], [manager])
				self.assertEqual(search_people(doctype, role, txt=self.student), [])
		self.assertEqual(search_people("LMS Course", EDITOR, txt=self.grader), [])
		found = search_people("LMS Course", GRADER, names=[self.grader, self.student, self.editor])
		self.assertEqual([row.name for row in found], [self.grader])

		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			search_people("LMS Course", EDITOR, txt=manager)

	def test_editors_and_conductors_run_live_classes_and_graders_do_not(self):
		batch = self.make_batch(published=1)
		self.add(batch, self.grader, GRADER)
		conductor = self._create_user(
			f"ppl-conductor-{frappe.generate_hash(length=6)}@example.com",
			"Con",
			"Ductor",
			["Course Creator"],
		).name
		self.add(batch, conductor, LIVE_CLASS_CONDUCTOR)
		live_class = frappe.get_doc(
			{
				"doctype": "LMS Live Class",
				"batch_name": batch.name,
				"title": "People Class",
				"date": nowdate(),
				"time": "10:00:00",
				"duration": 60,
				"timezone": "Asia/Kolkata",
				"host": "Administrator",
			}
		)
		live_class.set_new_name()
		live_class.db_insert()

		for user in (self.editor, conductor):
			with self.subTest(user=user):
				frappe.set_user(user)
				check_can_schedule_live_class(batch.name)
				frappe.set_user("Administrator")
				for ptype in ("write", "delete"):
					self.assertTrue(self.can("LMS Live Class", live_class.name, ptype, user))
		self.assertFalse(self.can("LMS Batch", batch.name, "write", conductor))
		certificate = frappe.get_doc(
			{"doctype": "LMS Certificate", "member": self.student, "batch_name": batch.name}
		)
		self.assertFalse(frappe.has_permission("LMS Certificate", "create", doc=certificate, user=conductor))

		frappe.set_user(self.grader)
		with self.assertRaises(frappe.PermissionError):
			check_can_schedule_live_class(batch.name)
		self.assertFalse(self.can("LMS Live Class", live_class.name, "write", self.grader))

	def test_the_patch_moves_instructors_and_evaluators_once(self):
		course = self.make_course(evaluator=self.grader)
		free = self.make_course(evaluator=self.grader)
		course.db_set("paid_certificate", 1, update_modified=False)
		batch = self.make_batch()
		frappe.db.set_value("Batch Course", batch.courses[0].name, "evaluator", self.grader)
		frappe.db.delete("LMS Role Assignment", {"parent": ("in", [course.name, free.name, batch.name])})

		migrate_people()
		migrate_people()

		course.reload()
		batch.reload()
		self.assertEqual(people(course), [(self.editor, EDITOR), (self.grader, GRADER)])
		self.assertEqual(people(batch), [(self.editor, EDITOR), (self.grader, GRADER)])
		# Its evaluator graded only a paid certificate.
		free.reload()
		self.assertEqual(people(free), [(self.editor, EDITOR)])
