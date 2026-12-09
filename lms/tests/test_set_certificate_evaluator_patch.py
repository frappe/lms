import frappe
from frappe.utils import add_to_date, now_datetime, nowdate

from lms.lms.doctype.lms_certificate.lms_certificate import get_default_certificate_template
from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0.set_certificate_evaluator_from_evaluation import execute


class TestSetCertificateEvaluatorPatch(BaseTestUtils):
	"""A certificate names the evaluator of the learner's latest pass."""

	def test_the_latest_pass_wins(self):
		learner = self._create_user_with_other_email("Patch Learner", [Role.STUDENT]).name
		first, latest = (
			self._create_user_with_other_email(name, [Role.EVALUATOR]).name
			for name in ("First Evaluator", "Latest Evaluator")
		)
		instructor = self._create_user_with_other_email("Patch Instructor", [Role.INSTRUCTOR]).name
		course = self._create_course(
			title=f"Patch Course {frappe.generate_hash(length=6)}", instructor=instructor
		).name
		self._create_enrollment(learner, course)
		certificate = frappe.get_doc(
			{
				"doctype": "LMS Certificate",
				"member": learner,
				"course": course,
				"issue_date": nowdate(),
				"template": get_default_certificate_template(),
			}
		).insert()
		# Inserted newest first, so creation order and insert order disagree.
		for evaluator, hours_ago in ((latest, 1), (first, 2)):
			frappe.get_doc(
				{
					"doctype": "LMS Certificate Evaluation",
					"member": learner,
					"course": course,
					"evaluator": evaluator,
					"status": "Pass",
					"date": nowdate(),
					"start_time": "10:00:00",
					"creation": add_to_date(now_datetime(), hours=-hours_ago),
				}
			).db_insert()

		execute()

		self.assertEqual(frappe.db.get_value("LMS Certificate", certificate.name, "evaluator"), latest)
