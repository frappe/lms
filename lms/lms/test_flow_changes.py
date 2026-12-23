# Copyright (c) 2026, Frappe and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from lms.lms import flow
from lms.lms.ai import setup
from lms.lms.test_helpers import BaseTestUtils


class TestFlowChanges(BaseTestUtils):
	"""A page follows what Flow builds for its user, but not what Lumi saves in a learner's lesson."""

	def setUp(self):
		super().setUp()
		self.learner = self._create_user("flow.changes@example.com", "Flow", "Changes", ["LMS Student"])
		author = self._create_user("flow.author@example.com", "Flow", "Author", ["Course Creator"])
		self.course = self._create_course(title="Flow Changes Course", instructor=author.name)
		self.enrollment = self._create_enrollment(self.learner.name, self.course.name)
		self.addCleanup(lambda: frappe.session.data.pop("agent", None))

	def _acting_in(self, agent: str) -> None:
		# Written straight to the table: the agent itself need not be set up for this test.
		session = frappe.get_doc({"doctype": "Flow Session", "title": "Lesson", "agent": agent})
		session.name = frappe.generate_hash(length=10)
		session.db_insert()
		frappe.session.data.agent = frappe._dict(
			name=agent, via="Flow", reference_doctype="Flow Session", reference_name=session.name
		)

	def _broadcasts(self) -> list:
		with patch.object(frappe, "publish_realtime") as publish:
			frappe.get_doc("LMS Enrollment", self.enrollment.name).db_set(
				"learner_situations", '["A colleague stared at them."]', update_modified=False
			)
		return [c for c in publish.call_args_list if c.args[0] == flow.FLOW_CHANGE_EVENT]

	def test_what_lumi_saves_in_a_lesson_is_not_followed(self):
		self._acting_in(setup.TUTOR)
		self.assertEqual(self._broadcasts(), [])

	def test_what_flow_builds_for_an_author_is_still_followed(self):
		self._acting_in(setup.COURSE_BUILDER)
		sent = self._broadcasts()
		self.assertEqual(len(sent), 1)
		self.assertEqual(sent[0].args[1]["doctype"], "LMS Enrollment")

	def test_a_save_outside_flow_is_not_broadcast(self):
		self.assertEqual(self._broadcasts(), [])
