# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
import frappe.client
from frappe.permissions import add_permission
from frappe.utils import nowdate

from lms.lms.api import get_user_certificates
from lms.lms.doctype.lms_certificate.lms_certificate import get_default_certificate_template
from lms.lms.test_helpers import BaseTestUtils


class TestCertificateMemberField(BaseTestUtils):
	"""A published certificate shows who earned it by name; the account is for staff."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.member, cls.visitor = (
			cls._create_user(f"cmf-{n}-{hash}@example.com", f"Cara{n}{hash}", "Field", ["LMS Student"])
			for n in "ab"
		)
		cls.instructor = cls._create_user(
			f"cmf-instr-{hash}@example.com", "Ivy", "Instr", ["Course Creator", "Batch Evaluator"]
		).name
		cls._create_evaluator(cls.instructor)
		cls.course = cls._create_course(f"Certificate Field {hash}", instructor=cls.instructor).name
		cls._create_enrollment(cls.member.name, cls.course)
		cls.published, cls.draft = (
			cls._certificate(course=cls.course, published=1),
			cls._certificate(published=0),
		)

	@classmethod
	def _certificate(cls, **values):
		return (
			frappe.get_doc(
				{
					"doctype": "LMS Certificate",
					"member": cls.member.name,
					"evaluator": cls.instructor,
					"issue_date": nowdate(),
					"template": get_default_certificate_template(),
					**values,
				}
			)
			.insert()
			.name
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_learner_does_not_read_or_list_the_certificates_of_others(self):
		frappe.set_user(self.visitor.name)
		self.assertRaises(frappe.PermissionError, frappe.client.get, "LMS Certificate", self.published)
		self.assertRaises(frappe.PermissionError, frappe.client.get_list, "LMS Certificate")

	def test_a_site_that_gives_learners_read_back_still_hides_them(self):
		self.addCleanup(frappe.clear_cache, doctype="LMS Certificate")
		add_permission("LMS Certificate", "LMS Student", 0)
		frappe.set_user(self.visitor.name)
		self.assertRaises(frappe.PermissionError, frappe.client.get, "LMS Certificate", self.published)
		self.assertEqual(frappe.client.get_list("LMS Certificate"), [])

	def test_the_standard_print_leaves_out_the_accounts(self):
		for user in ("Guest", self.visitor.name):
			with self.subTest(user=user):
				frappe.set_user(user)
				html = frappe.get_print("LMS Certificate", self.published, "Standard")
				self.assertIn(self.member.full_name, html)
				self.assertNotIn(self.member.name, html)
				self.assertNotIn(self.instructor, html)

	def test_the_certificate_itself_still_prints(self):
		template = get_default_certificate_template()
		for user, name in (
			("Guest", self.published),
			(self.visitor.name, self.published),
			(self.member.name, self.published),
			(self.member.name, self.draft),
		):
			with self.subTest(user=user, name=name):
				frappe.set_user(user)
				self.assertIn(self.member.full_name, frappe.get_print("LMS Certificate", name, template))

	def test_a_member_prints_a_draft_that_was_never_shared(self):
		frappe.db.delete("DocShare", {"share_doctype": "LMS Certificate", "share_name": self.draft})
		frappe.set_user(self.member.name)
		html = frappe.get_print("LMS Certificate", self.draft, get_default_certificate_template())
		self.assertIn(self.member.full_name, html)

	def test_an_unpublished_certificate_prints_for_its_member_only(self):
		frappe.set_user(self.visitor.name)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_print("LMS Certificate", self.draft, "Standard")

	def test_a_profile_lists_published_certificates_and_the_members_own(self):
		def names(user):
			frappe.set_user(user)
			return {row.name for row in get_user_certificates(self.member.username)}

		self.assertEqual(names(self.visitor.name), {self.published})
		self.assertEqual(names(self.member.name), {self.published, self.draft})

	def test_staff_still_read_and_set_the_member(self):
		frappe.set_user(self.instructor)
		self.assertEqual(
			frappe.client.get("LMS Certificate", self.published)["member"],
			self.member.name,
		)
		learner = self.visitor.name
		self._create_enrollment(learner, self.course)
		certificate = frappe.get_doc(
			{
				"doctype": "LMS Certificate",
				"member": learner,
				"course": self.course,
				"evaluator": self.instructor,
				"issue_date": nowdate(),
				"template": get_default_certificate_template(),
			}
		).insert()
		self.assertEqual((certificate.member, certificate.evaluator), (learner, self.instructor))
