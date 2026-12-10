import unittest
from collections.abc import Callable
from contextlib import contextmanager

import frappe
import frappe.client

from lms.lms.test_helpers import DOCUMENT_CACHE_PREFIX
from lms.tests.permission_fixtures import PermissionMatrixCase
from lms.tests.permission_rules import (
	DENIALS,
	HAS_FRAPPE_MCP,
	INSTRUCTOR_ONLY,
	KNOWN_HOLES,
	PATHS,
	ROWS,
	SELF,
	UNIQUE,
	Row,
	same_value,
)


class TestPermissionMatrix(PermissionMatrixCase):
	@contextmanager
	def acting_as(self, actor):
		"""Every attempt is undone, so each row sees the same fixtures."""
		frappe.db.savepoint("permission_matrix")
		frappe.set_user(self.users[actor])
		try:
			yield
		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback(save_point="permission_matrix")
			frappe.cache.delete_keys(DOCUMENT_CACHE_PREFIX)
			frappe.local.message_log = []

	def resolve(self, value, actor):
		if isinstance(value, dict):
			return {key: self.resolve(item, actor) for key, item in value.items()}
		if isinstance(value, list):
			return [self.resolve(item, actor) for item in value]
		if value == SELF:
			return self.users[actor]
		if value == UNIQUE:
			return f"PM {frappe.generate_hash(length=8)}"
		return value

	def stored_as_sent(self, doctype, name, payload, fields) -> bool:
		return all(same_value(frappe.db.get_value(doctype, name, field), payload[field]) for field in fields)

	def attempt(self, row: Row, path: Callable) -> tuple[bool, str]:
		"""Whether `row.actor` got the effect `row.action` asks for through `path`, and why not."""
		kind, _, variant = row.action.partition("+")
		name = self.targets.get((row.doctype, variant)) or self.targets.get(row.doctype)
		scenario = self.scenarios.get((row.doctype, row.action))
		with self.acting_as(row.actor):
			payload = self.resolve(scenario.payload, row.actor) if scenario else None
			try:
				result = self.run_path(kind, path, row.doctype, name, payload)
			except frappe.LinkExistsError as error:
				# delete_doc checks permission before on_trash and the link check, so this
				# refusal is about the data, raised only to someone allowed to delete.
				return kind == "delete", f"LinkExistsError: {error}"
			except DENIALS as error:
				return False, f"{type(error).__name__}: {error}"
			frappe.set_user("Administrator")
			return self.took_effect(kind, row.doctype, name, payload, scenario, result), "not stored"

	def run_path(self, kind, path, doctype, name, payload):
		if kind == "create":
			return path(doctype, dict(payload))
		if kind == "write":
			return path(doctype, name, dict(payload))
		return path(doctype, name)

	def took_effect(self, kind, doctype, name, payload, scenario, result) -> bool:
		if kind == "list":
			return name in [row["name"] if isinstance(row, dict) else row for row in result]
		if kind == "create":
			return self.stored_as_sent(doctype, result["name"], payload, scenario.tampered)
		if kind == "write":
			return self.stored_as_sent(doctype, name, payload, payload)
		if kind == "delete":
			return not frappe.db.exists(doctype, name)
		return True

	def observe(self, row: Row) -> tuple[bool, dict[str, str]]:
		"""Allowed if any path allows it. Each path's outcome is returned to name the leak."""
		kind = row.action.split("+")[0]
		outcomes = {}
		for label, path in PATHS[kind].items():
			allowed, reason = self.attempt(row, path)
			outcomes[label] = "allowed" if allowed else reason
		return any(outcome == "allowed" for outcome in outcomes.values()), outcomes

	def check(self, kind):
		for row in [row for row in ROWS if row.action.split("+")[0] == kind]:
			with self.subTest(doctype=row.doctype, actor=row.actor, action=row.action):
				observed, outcomes = self.observe(row)
				key = (row.doctype, row.actor, row.action)
				if key in KNOWN_HOLES:
					self.assertEqual(
						observed, not row.expected, f"{key} is fixed: remove it from KNOWN_HOLES"
					)
				else:
					self.assertEqual(observed, row.expected, f"{key}: {outcomes}")

	def test_read(self):
		self.check("read")

	def test_list(self):
		self.check("list")

	def test_create(self):
		self.check("create")

	def test_write(self):
		self.check("write")

	def test_delete(self):
		self.check("delete")

	def test_learners_reach_course_content_through_lms_endpoints(self):
		from lms.lms.catalog import get_courses
		from lms.lms.doctype.course_chapter.course_chapter import get_course_outline
		from lms.lms.doctype.course_lesson.course_lesson import get_lesson

		self.addCleanup(self._set_guest_access, 1)
		search = {"title": self.hash}
		for actor, allowed in (("guest", 1), ("guest", 0), ("outsider", 1), ("enrolled", 1)):
			self._set_guest_access(allowed)
			with self.subTest(actor=actor, guest_access=allowed), self.acting_as(actor):
				courses = {row.name for row in get_courses(filters=dict(search), limit_page_length=50)}
				self.assertEqual(self.course in courses, bool(allowed))
				self.assertNotIn(self.draft_course, courses)
				outline = get_course_outline(self.course)
				self.assertEqual(bool(outline), bool(allowed))
				preview = get_lesson(self.course, 2, 1)
				self.assertEqual(preview.get("name") == self.preview_lesson, bool(allowed))
				self.assertEqual(
					get_lesson(self.course, 1, 1).get("name") == self.lesson, actor == "enrolled"
				)
				self.assertEqual(get_course_outline(self.draft_course), [])

	def test_learners_read_no_lms_doctype_over_rest(self):
		doctypes = frappe.get_all(
			"DocType",
			filters={"module": ("in", frappe.get_module_list("lms")), "istable": 0, "issingle": 0},
			pluck="name",
		)
		for actor in ("guest", "enrolled", "outsider"):
			with self.subTest(actor=actor), self.acting_as(actor):
				readable = [
					doctype
					for doctype in doctypes
					if frappe.has_permission(doctype, "select") or frappe.has_permission(doctype, "read")
				]
				self.assertEqual(readable, [])

	def test_instructor_fields_reach_only_staff(self):
		"""instructor_content and instructor_notes are permlevel 1, which no learner role reads."""
		from lms.lms.doctype.course_lesson.course_lesson import get_lesson

		fields = ("instructor_content", "instructor_notes")
		for actor in ("instructor", "moderator"):
			for label, path in PATHS["read"].items():
				with self.subTest(actor=actor, path=label), self.acting_as(actor):
					doc = path("Course Lesson", self.lesson)
					self.assertEqual([doc.get(field) == INSTRUCTOR_ONLY for field in fields], [True, True])
		with self.acting_as("enrolled"):
			lesson = get_lesson(self.course, 1, 1)
			self.assertEqual(lesson.get("name"), self.lesson)
			self.assertNotIn(INSTRUCTOR_ONLY, [lesson.get(field) for field in fields])

	def test_instructor_rows_reach_only_moderators(self):
		targets = {"LMS Course": self.course, "LMS Batch": self.batch}
		for doctype, name in targets.items():
			for actor in ("enrolled", "instructor", "other_creator", "evaluator", "moderator"):
				sees = actor == "moderator"
				for label, path in PATHS["read"].items():
					with self.subTest(doctype=doctype, actor=actor, path=label), self.acting_as(actor):
						try:
							seen = bool(path(doctype, name).get("instructors"))
						except frappe.PermissionError:
							seen = False
						self.assertEqual(seen, sees)
				with self.subTest(doctype=doctype, actor=actor, path="get_list"), self.acting_as(actor):
					rows = []
					for query in (
						{
							"doctype": doctype,
							"fields": ["name", "instructors.instructor"],
							"filters": {"name": name},
						},
						{
							"doctype": "Course Instructor",
							"fields": ["instructor"],
							"filters": {"parent": name},
							"parent_doctype": doctype,
						},
					):
						try:
							rows += frappe.get_list(**query)
						except frappe.PermissionError:
							pass
					self.assertEqual(any(row.get("instructor") for row in rows), sees)

	@unittest.skipUnless(HAS_FRAPPE_MCP, "this Frappe has no frappe.mcp; the matrix drives its v2 handlers")
	def test_mcp_exposes_the_document_tools_the_matrix_drives(self):
		from frappe.mcp.tools import registry

		tools = {"get_document", "list_documents", "create_document", "update_document", "delete_document"}
		self.assertLessEqual(tools, {tool.name for tool in registry()})

	def test_matrix_is_well_formed(self):
		keys = [(row.doctype, row.actor, row.action) for row in ROWS]
		self.assertEqual(len(keys), len(set(keys)), "duplicate rows")
		self.assertLessEqual(set(KNOWN_HOLES), set(keys), "KNOWN_HOLES names a row the matrix lacks")
		self.assertLessEqual({row.actor for row in ROWS}, set(self.users))
		for row in ROWS:
			if row.action.split("+")[0] in ("create", "write"):
				self.assertIn((row.doctype, row.action), self.scenarios)

	def test_fixtures_hold_the_values_the_writes_change(self):
		"""A write that sends the stored value would read as allowed for everyone."""
		for (doctype, action), scenario in self.scenarios.items():
			if action.startswith("write"):
				with self.subTest(doctype=doctype, action=action):
					self.assertFalse(
						self.stored_as_sent(
							doctype, self.targets[doctype], scenario.payload, scenario.payload
						)
					)
