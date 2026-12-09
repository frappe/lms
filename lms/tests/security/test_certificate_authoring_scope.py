# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""An LMS Instructor reads and prints a published certificate by name; issuing, changing and
deleting one is for the authors of its course or, for a batch certificate, of
its batch. course, batch_name and member are set_only_once, so a save cannot re-home it."""

import frappe
from frappe.utils import nowdate

from lms.lms.doctype.lms_certificate.lms_certificate import get_default_certificate_template
from lms.lms.roles import Member, Role
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_evaluator_by_username


class TestCertificateAuthoringScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"cas-auth-{hash}@example.com", "Au", "Thor", ["LMS Instructor"]).name
		cls.other_creator = cls._create_user(
			f"cas-other-{hash}@example.com", "Ot", "Her", ["LMS Instructor"]
		).name
		cls.moderator = cls._create_user(f"cas-mod-{hash}@example.com", "Mo", "Derator", ["Moderator"]).name
		cls.learner = cls._create_user(f"cas-learn-{hash}@example.com", "Le", "Arner", ["LMS Student"]).name
		evaluator = cls._create_user(f"cas-eval-{hash}@example.com", "Ev", "Al", ["LMS Evaluator"]).name
		cls._create_evaluator(evaluator)
		cls.evaluator = evaluator
		cls.former_evaluator = cls._create_user(
			f"cas-former-{hash}@example.com", "Fo", "Rmer", ["LMS Evaluator"]
		).name
		cls._create_evaluator(cls.former_evaluator)
		Member(cls.former_evaluator).revoke(Role.EVALUATOR)
		cls.batch_author = cls._create_user(
			f"cas-batch-{hash}@example.com", "Ba", "Tch", ["LMS Instructor"]
		).name
		cls._require_no_moderators(cls.author, cls.other_creator, cls.batch_author)

		cls.course = cls._create_course(title=f"Cert Scope {hash}", instructor=cls.author).name
		cls.other_course = cls._create_course(
			title=f"Other Cert Scope {hash}", instructor=cls.other_creator
		).name
		cls._create_enrollment(cls.learner, cls.course)
		cls._create_enrollment(cls.learner, cls.other_course)
		batch = cls._create_batch(
			cls.course, instructor=cls.author, title=f"Cert Scope Batch {hash}", evaluator=evaluator
		)
		batch.append("instructors", {"instructor": cls.batch_author})
		batch.save()
		cls.batch = batch.name
		cls._create_batch_enrollment(cls.learner, cls.batch)

	def setUp(self):
		super().setUp()
		self.certificate = self._certificate(course=self.course).insert()

	def _certificate(self, **fields):
		return frappe.get_doc(
			{
				"doctype": "LMS Certificate",
				"member": self.learner,
				"issue_date": nowdate(),
				"template": get_default_certificate_template(),
				"published": 1,
				**fields,
			}
		)

	def _can(self, user, ptype, doc=None):
		return frappe.has_permission("LMS Certificate", ptype, doc=doc or self.certificate, user=user)

	def test_every_course_creator_reads_and_prints_it(self):
		for ptype in ("read", "select", "print"):
			self.assertTrue(self._can(self.other_creator, ptype))
		# Opened by name, never listed: the list would name every certified learner.
		frappe.set_user(self.other_creator)
		self.assertNotIn(self.certificate.name, frappe.get_list("LMS Certificate", pluck="name"))

	def test_only_the_courses_authors_change_it(self):
		for ptype in ("write", "delete"):
			with self.subTest(ptype=ptype):
				self.assertTrue(self._can(self.author, ptype))
				self.assertTrue(self._can(self.moderator, ptype))
				self.assertFalse(self._can(self.other_creator, ptype))

	def test_another_course_creator_cannot_save_it(self):
		frappe.set_user(self.other_creator)
		doc = frappe.get_doc("LMS Certificate", self.certificate.name)
		doc.published = 0
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_a_course_creator_issues_one_for_their_own_course_only(self):
		own = self._certificate(course=self.course)
		other = self._certificate(course=self.other_course)
		self.assertTrue(self._can(self.author, "create", own))
		self.assertFalse(self._can(self.author, "create", other))
		self.assertTrue(self._can(self.other_creator, "create", other))

	def test_it_cannot_be_moved_into_another_authors_course(self):
		for user in (self.author, self.other_creator):
			with self.subTest(user=user):
				frappe.set_user(user)
				doc = frappe.get_doc("LMS Certificate", self.certificate.name)
				doc.course = self.other_course
				with self.assertRaises((frappe.PermissionError, frappe.CannotChangeConstantError)):
					doc.save()
				frappe.set_user("Administrator")
				self.assertEqual(frappe.db.get_value("LMS Certificate", doc.name, "course"), self.course)

	def test_a_batch_author_issues_a_batch_certificate(self):
		doc = self._certificate(batch_name=self.batch)
		self.assertTrue(self._can(self.author, "create", doc))
		self.assertFalse(self._can(self.other_creator, "create", doc))

	def test_a_batch_author_issues_one_for_the_batchs_own_courses_only(self):
		in_batch = self._certificate(course=self.course, batch_name=self.batch)
		outside = self._certificate(course=self.other_course, batch_name=self.batch)
		self.assertTrue(self._can(self.batch_author, "create", in_batch))
		self.assertFalse(self._can(self.batch_author, "create", outside))
		self.assertFalse(self._can(self.author, "create", outside))

	def test_its_evaluator_must_grade(self):
		for user in (self.other_creator, self.former_evaluator):
			with self.subTest(user=user), self.assertRaisesRegex(frappe.ValidationError, "not an evaluator"):
				self._certificate(course=self.other_course, evaluator=user).insert()
		self._certificate(course=self.other_course, evaluator=self.evaluator).insert()

	def test_a_batch_certificate_names_only_a_grading_evaluator(self):
		username = frappe.db.get_value("User", self.former_evaluator, "username")
		with self.assertRaisesRegex(frappe.ValidationError, "not an evaluator"):
			get_evaluator_by_username(username)
		username = frappe.db.get_value("User", self.evaluator, "username")
		self.assertEqual(get_evaluator_by_username(username), self.evaluator)
