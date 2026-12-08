# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import frappe
from frappe.utils import getdate

from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import get_own_feedback
from lms.lms.test_helpers import BaseTestUtils


class TestBatchEvaluatorRecordScope(BaseTestUtils):
	"""A Batch Evaluator reads batch feedback and live class attendance only of the batches
	they evaluate; a learner keeps their own feedback."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		instructor = cls._create_user_with_other_email("Ines", ["Course Creator"])
		cls.evaluator = cls._create_user_with_other_email("Evan", ["Batch Evaluator"])
		cls._create_evaluator(cls.evaluator.name)
		cls.learner = cls._create_user_with_other_email("Lou", ["LMS Student"])
		course = cls._create_course(
			f"Scope {frappe.generate_hash(length=6)}", instructor=instructor.name
		).name
		cls.rows = {}
		for tag, evaluator in (("evaluated", cls.evaluator.name), ("other", None)):
			batch = cls._create_batch(
				course, instructor=instructor.name, title=f"Scope {tag} {course}", evaluator=evaluator
			).name
			cls._create_batch_enrollment(cls.learner.name, batch)
			live_class = cls.seed("LMS Live Class", title=tag, batch_name=batch, date=getdate(), duration=60)
			cls.rows[tag] = {
				"LMS Batch Feedback": cls.seed(
					"LMS Batch Feedback", batch=batch, member=cls.learner.name, owner=cls.learner.name
				),
				"LMS Live Class Participant": cls.seed(
					"LMS Live Class Participant", live_class=live_class, member=cls.learner.name
				),
			}

	@classmethod
	def seed(cls, doctype: str, **fields) -> str:
		doc = frappe.new_doc(doctype)
		doc.update(fields)
		doc.name = frappe.generate_hash(length=12)
		doc.db_insert()
		frappe.db.set_value(doctype, doc.name, "owner", fields.get("owner", "Administrator"))
		return doc.name

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_an_evaluator_reads_only_the_batches_they_evaluate(self):
		frappe.set_user(self.evaluator.name)
		for doctype in ("LMS Batch Feedback", "LMS Live Class Participant"):
			with self.subTest(doctype=doctype):
				evaluated, other = self.rows["evaluated"][doctype], self.rows["other"][doctype]
				names = frappe.get_list(doctype, pluck="name", limit=0)
				self.assertIn(evaluated, names)
				self.assertNotIn(other, names)
				self.assertTrue(frappe.has_permission(doctype, "read", evaluated))
				self.assertFalse(frappe.has_permission(doctype, "read", other))

	def test_a_learner_keeps_their_own_feedback(self):
		feedback = [self.rows[tag]["LMS Batch Feedback"] for tag in ("evaluated", "other")]
		batches = [frappe.db.get_value("LMS Batch Feedback", name, "batch") for name in feedback]
		frappe.set_user(self.learner.name)
		self.assertEqual([get_own_feedback(batch).name for batch in batches], feedback)
