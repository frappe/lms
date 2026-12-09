import json
import os
import tempfile
from unittest.mock import patch

import frappe
from frappe.permissions import add_permission
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_to_date, now_datetime, nowdate

from lms.lms.doctype.lms_certificate.lms_certificate import get_default_certificate_template
from lms.lms.people import EDITOR, add_missing_rows, get_active_graders
from lms.lms.roles import Member, Role
from lms.lms.scorm import storage
from lms.lms.telemetry import DEMO_BATCH_KEY
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v0_0 import assignment_file_type
from lms.patches.v2_0 import (
	backfill_lesson_assessment_placements,
	clean_lesson_content,
	create_evaluator_schedules,
	forget_cleared_demo_batch,
	grant_instructor_to_batch_evaluators,
	keep_quiz_completion_on_passing,
	migrate_raven_rule_vocabulary,
	move_evaluator_fields_to_people,
	remove_learner_shares,
	rename_staff_roles,
	repair_program_member_rows,
	set_certificate_evaluator_from_evaluation,
	set_submission_course_and_batch,
	share_enrollment,
)
from lms.patches.v2_0 import move_public_scorm_to_private as relocation
from lms.patches.v2_0 import rename_evaluator_schedule_doctypes as rename_patch
from lms.patches.v2_0 import scorm_package_records as patch_module
from lms.patches.v2_0 import unhide_existing_test_cases as unhide_patch
from lms.patches.v2_0.grant_instructor_to_batch_evaluators import CREATED_DOCTYPES, get_batch_workers
from lms.patches.v2_0.keep_quiz_completion_on_passing import PASSING_FIELDS
from lms.tests.scorm_helpers import make_package_zip


class TestAssignmentFileTypePatch(BaseTestUtils):
	def setUp(self):
		super().setUp()
		reload_doc = patch("frappe.reload_doc")
		self.reload_doc = reload_doc.start()
		self.addCleanup(reload_doc.stop)

	def test_clears_file_type_only_on_lessons_without_a_question(self):
		instructor = self._create_user(
			"file-type-patch-instructor@example.com", "Instructor", "Test", ["LMS Instructor"]
		)
		course = self._create_course(
			title=f"File Type Patch {frappe.generate_hash(length=6)}", instructor=instructor.email
		)
		chapter = self._create_chapter(None, course.name)
		with_question = self._create_lesson("With question", chapter.name, course.name)
		without_question = self._create_lesson("Without question", chapter.name, course.name)
		frappe.db.set_value(
			"Course Lesson", with_question.name, {"file_type": "PDF", "question": "Upload it"}
		)
		frappe.db.set_value("Course Lesson", without_question.name, {"file_type": "PDF", "question": ""})

		assignment_file_type.execute()

		self.assertEqual(frappe.db.get_value("Course Lesson", with_question.name, "file_type"), "PDF")
		self.assertFalse(frappe.db.get_value("Course Lesson", without_question.name, "file_type"))


def _editorjs(*blocks):
	return json.dumps({"time": 1765194986690, "blocks": list(blocks), "version": "2.29.0"})


def _quiz_block(quiz):
	return {"id": "q1", "type": "quiz", "data": {"quiz": quiz}}


class TestBackfillLessonAssessmentPlacements(BaseTestUtils):
	"""A lesson authored before the placement table existed carries no rows."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.hash = frappe.generate_hash(length=6)
		self.author = self._create_user(
			f"backfill-author-{self.hash}@example.com", "Backfill", "Author", ["LMS Instructor"]
		)
		self.course = self._create_course(f"Backfill course {self.hash}", self.author.email)
		self.chapter = self._create_chapter(f"Backfill chapter {self.hash}", self.course.name)
		self.questions = self._create_quiz_questions()
		self.quiz = self._create_quiz(self.questions, title=f"Backfill quiz {self.hash}")

	def _unplaced_lesson(self, title, content=None, instructor_content=None):
		"""A lesson as it looked before the table shipped: saved, then its rows removed."""
		lesson = self._create_lesson(f"{title} {self.hash}", self.chapter.name, self.course.name, content)
		if instructor_content is not None:
			lesson.instructor_content = instructor_content
			lesson.save()
		self._strip_placements(lesson.name)
		return lesson.name

	def _strip_placements(self, lesson):
		frappe.db.delete("LMS Lesson Assessment", {"parent": lesson, "parenttype": "Course Lesson"})

	def _placements(self, lesson):
		return [
			(row.assessment_type, row.assessment_name, row.instructor_only)
			for row in frappe.get_doc("Course Lesson", lesson).assessments
		]

	def test_an_unplaced_lesson_gets_its_rows(self):
		lesson = self._unplaced_lesson("Backfill lesson one", content=_editorjs(_quiz_block(self.quiz.name)))
		self.assertEqual(self._placements(lesson), [])
		backfill_lesson_assessment_placements.execute()
		self.assertEqual(self._placements(lesson), [("LMS Quiz", self.quiz.name, 0)])


class TestCleanLessonContentPatch(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor"])
		self.course = self._create_course(title="Clean Content Course")
		self.chapter = self._create_chapter("Clean Content Chapter", self.course.name)

	def _seed(self, title, content, instructor_content=None):
		lesson = self._create_lesson(title, self.chapter.name, self.course.name)
		frappe.db.set_value(
			"Course Lesson",
			lesson.name,
			{"content": content, "instructor_content": instructor_content},
			update_modified=False,
		)
		return lesson.name

	def _stored(self, name):
		return frappe.db.get_value("Course Lesson", name, ["content", "instructor_content", "modified"])

	def test_cleans_markup_in_a_key_and_a_value(self):
		name = self._seed(
			"Lesson with markup",
			json.dumps({"blocks": [{"type": "paragraph", "data": {"text": "<img src=x onerror=alert(1)>"}}]}),
			json.dumps({"<svg onload=alert(1)>": "x", "blocks": []}),
		)
		modified = self._stored(name)[2]
		clean_lesson_content.execute()
		content, instructor_content, after = self._stored(name)
		self.assertNotIn("onerror", content)
		self.assertNotIn("onload", instructor_content)
		self.assertEqual(after, modified)


class TestEvaluatorRoleCRUD(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.admin = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor", "LMS Evaluator"]
		)
		cls.test_user = cls._create_user("eval_test@example.com", "Eval", "Tester", ["LMS Student"])

	def _has_schedule(self, user):
		return frappe.db.exists("Evaluator Schedule", {"evaluator": user})

	def test_the_backfill_gives_every_holder_a_schedule(self):
		holder = self._create_user_with_other_email("Backfill", ["LMS Evaluator"]).name
		frappe.delete_doc("Evaluator Schedule", holder)
		create_evaluator_schedules.execute()
		create_evaluator_schedules.execute()
		self.assertTrue(self._has_schedule(holder))


class TestLearnersAreSystemUsers(IntegrationTestCase):
	def new_user(self, email: str, *roles: str):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": "New", "send_welcome_email": False})
		for role in roles:
			user.append("roles", {"role": role})
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		return user.insert(ignore_permissions=True)

	def test_the_patch_moves_existing_learners_and_leaves_staff_defaults(self):
		from lms.patches.v2_0 import make_lms_users_system_users

		learner = self.new_user(f"{frappe.generate_hash(length=8)}@example.com")
		staff = self.new_user(f"{frappe.generate_hash(length=8)}@example.com", "Website Manager")
		for user in (learner, staff):
			frappe.db.set_value(
				"User",
				user.name,
				{"user_type": "Website User", "default_app": None},
			)
			frappe.db.set_value("Notification Settings", user.name, "enable_email_event_reminders", 1)
		frappe.db.set_value("Role", Role.STUDENT, "desk_access", 0)

		make_lms_users_system_users.execute()

		self.assertEqual(frappe.db.get_value("Role", Role.STUDENT, "desk_access"), 1)
		rows = {
			user.name: frappe.db.get_value("User", user.name, ["user_type", "default_app"], as_dict=True)
			for user in (learner, staff)
		}
		self.assertEqual(rows[learner.name], {"user_type": "System User", "default_app": "lms"})
		self.assertEqual(rows[staff.name], {"user_type": "System User", "default_app": None})
		self.assertEqual(
			frappe.db.get_value("Notification Settings", learner.name, "enable_email_event_reminders"), 0
		)


class TestLearnerRestOffPatches(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.learner = cls._create_user("rest-off-learner@example.com", "Rest", "Learner", [Role.STUDENT])
		cls.staff = cls._create_user("rest-off-staff@example.com", "Rest", "Staff", [Role.INSTRUCTOR])

	def test_learner_and_everyone_shares_go_and_staff_shares_stay(self):
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture
		source = frappe.get_doc({"doctype": "LMS Source", "source": "rest-off-source"}).insert(
			ignore_permissions=True, ignore_if_duplicate=True
		)
		for user, everyone in ((self.learner.name, 0), (self.staff.name, 0), (None, 1)):
			frappe.share.add_docshare(
				"LMS Source", source.name, user, everyone=everyone, flags={"ignore_share_permission": True}
			)

		remove_learner_shares.execute()

		shares = frappe.get_all(
			"DocShare", {"share_doctype": "LMS Source", "share_name": source.name}, ["user", "everyone"]
		)
		self.assertEqual([(row.user, row.everyone) for row in shares], [(self.staff.name, 0)])


class TestMovePublicScormToPrivate(UnitTestCase):
	def setUp(self):
		self._tmp = tempfile.TemporaryDirectory()
		self.site = self._tmp.name
		self.public_root = os.path.join(self.site, "public", "scorm")
		self.private_root = os.path.join(self.site, "private", "scorm")
		self.superseded_root = os.path.join(self.site, "private", "scorm_superseded")

		os.makedirs(self.public_root)
		os.makedirs(self.private_root)
		# A sibling under public/ that has nothing to do with SCORM and must survive.
		self.public_files = os.path.join(self.site, "public", "files")
		os.makedirs(self.public_files)
		open(os.path.join(self.public_files, "logo.png"), "w").close()

	def tearDown(self):
		self._tmp.cleanup()

	def _package(self, root, course="a-course", title="a-chapter", body="legacy"):
		path = os.path.join(root, course, title)
		os.makedirs(path)
		with open(os.path.join(path, "index.html"), "w") as f:
			f.write(body)
		return path

	def _relocate(self, roots=None):
		# Course Chapter is not what these cases are about; _report_unclaimed has its own.
		with patch.object(relocation, "_report_unclaimed", lambda packages: 0):
			return relocation.relocate(roots or [self.public_root], self.private_root, self.superseded_root)

	def _read(self, *path):
		with open(os.path.join(*path)) as f:
			return f.read()

	def test_a_legacy_package_moves_into_private(self):
		source = self._package(self.public_root)
		summary = self._relocate()

		self.assertEqual(summary["moved"], 1)
		self.assertFalse(os.path.exists(source))
		self.assertEqual(self._read(self.private_root, "a-course", "a-chapter", "index.html"), "legacy")


class TestPeopleTable(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.suffix = suffix = frappe.generate_hash(length=6)
		cls.editor = cls._create_user(f"pt-editor-{suffix}@example.com", "Pt", "Editor", ["LMS Instructor"])
		cls.first = cls._create_user(f"pt-first-{suffix}@example.com", "Pt", "First", ["LMS Evaluator"])
		cls.second = cls._create_user(f"pt-second-{suffix}@example.com", "Pt", "Second", ["LMS Evaluator"])
		cls.course = cls._create_course(f"People Table {suffix}", instructor=cls.editor.name)
		cls.batch = cls._create_batch(
			cls.course.name, instructor=cls.editor.name, title=f"People Table {suffix}", evaluator=None
		)

	def test_the_patch_makes_a_course_evaluator_a_grader_only_of_a_paid_certificate(self):
		free = self._create_course(f"People Table Free {self.suffix}", instructor=self.editor.name).name
		rows = [(self.course.name, self.first.name, 1), (free, self.second.name, 0)]
		real_sql = frappe.db.sql

		def sql(query, *args, **kwargs):
			return rows if "from `tabLMS Course`" in query else real_sql(query, *args, **kwargs)

		with (
			patch.object(
				frappe.db, "has_column", side_effect=lambda doctype, _column: doctype == "LMS Course"
			),
			patch.object(frappe.db, "sql", side_effect=sql),
		):
			move_evaluator_fields_to_people.execute()

		self.assertIn(self.first.name, get_active_graders(self.course.name))
		self.assertEqual(get_active_graders(free), [])


class TestProgrammingExerciseSchema(BaseTestUtils):
	def test_backfill_patch_unhides_existing_rows_and_is_idempotent(self):
		exercise = frappe.get_doc(
			{
				"doctype": "LMS Programming Exercise",
				"title": frappe.generate_hash(length=8),
				"language": "Python",
				"problem_statement": "<p>Add two integers.</p>",
				"test_cases": [
					{"input": "2 3", "expected_output": "5"},
					{"input": "4 5", "expected_output": "9"},
					{"input": "6 7", "expected_output": "13"},
				],
			}
		).insert()

		test_case_names = [test_case.name for test_case in exercise.test_cases]
		for name in test_case_names:
			self.assertEqual(frappe.db.get_value("LMS Test Case", name, "hidden"), 1)

		# The patch runs inside the migrate's transaction and must never commit part
		# of it; the mock also keeps any commit from escaping the runner rollback.
		with patch.object(frappe.db, "commit") as commit:
			unhide_patch.execute()

			for name in test_case_names:
				self.assertEqual(frappe.db.get_value("LMS Test Case", name, "hidden"), 0)

			unhide_patch.execute()

			for name in test_case_names:
				self.assertEqual(frappe.db.get_value("LMS Test Case", name, "hidden"), 0)

		commit.assert_not_called()


def _leaf(rule_type, config, provider="LMS"):
	"""One stored condition, in the shape `member_rules_json` holds."""
	return {
		"label": "",
		"provider": provider,
		"rule_type": rule_type,
		"status": "Active",
		"config": config,
	}


def _tree(*leaves):
	return {"conjunctions": ["or"] * max(len(leaves) - 1, 0), "conditions": list(leaves)}


class TestExecuteAgainstStoredMappings(IntegrationTestCase):
	def setUp(self):
		if not frappe.db.table_exists("Raven Channel Mapping"):
			self.skipTest("raven_integration is not installed on this site")

	def _mapping_holding(self, tree) -> str:
		suffix = frappe.generate_hash(length=8)
		workspace = frappe.new_doc("Raven Workspace Mapping")
		workspace.workspace_label = f"Vocabulary Patch {suffix}"
		workspace.workspace_type = "Private"
		workspace.flags.skip_raven_create = True
		workspace.insert()

		channel = frappe.new_doc("Raven Channel Mapping")
		channel.channel_label = f"Vocabulary Patch {suffix}"
		channel.workspace = workspace.name
		channel.channel_type = "Private"
		channel.flags.skip_raven_create = True
		channel.insert()

		frappe.db.set_value(
			"Raven Channel Mapping",
			channel.name,
			"member_rules_json",
			json.dumps(tree),
			update_modified=False,
		)
		return channel.name

	def _stored(self, name):
		return json.loads(frappe.db.get_value("Raven Channel Mapping", name, "member_rules_json"))

	def test_execute_rewrites_a_stored_tree_and_leaves_the_rest_where_it_is(self):
		converted = self._mapping_holding(
			_tree(_leaf("Students of Courses", {"courses": ["Course A"], "payment_filter": "Paid"}))
		)
		left_alone = _tree(_leaf("Staff", {"staff_role": "Mentor"}))
		untouched = self._mapping_holding(left_alone)

		migrate_raven_rule_vocabulary.execute()

		leaf = self._stored(converted)["conditions"][0]
		self.assertEqual(leaf["rule_type"], "Student")
		self.assertEqual(
			leaf["config"],
			{
				"courses": ["Course A"],
				"payment_filter": "Paid",
				"student_scope": "Enrolled",
				"enrolled_in": "Courses",
			},
		)
		# A row the patch has nothing to say about is not rewritten at all, so a
		# mapping holding a condition with no equivalent keeps it verbatim.
		self.assertEqual(self._stored(untouched), left_alone)


class TestRenameEvaluatorSchedulePatch(IntegrationTestCase):
	"""The rename itself was checked by migrating a site with the old names; here, the refusals."""

	def test_a_rerun_after_the_slot_rename_renames_only_course_evaluator(self):
		real_exists = frappe.db.exists
		renamed = []

		def exists(doctype, name=None, *args, **kwargs):
			if (doctype, name) == ("DocType", "Course Evaluator"):
				return name
			if doctype == "DocField" and name == {
				"parent": "Course Evaluator",
				"fieldtype": "Table",
				"options": "Evaluator Slot",
			}:
				return "row"
			return real_exists(doctype, name, *args, **kwargs)

		def rename_doc(doctype, old, new, **kwargs):
			renamed.append((old, new, frappe.flags.in_import))

		with (
			patch.object(frappe.db, "exists", side_effect=exists),
			patch.object(frappe.db, "sql_list", return_value=[]),
			patch.object(rename_patch, "rename_doc", side_effect=rename_doc),
			patch.dict(frappe.flags, {"ignore_route_conflict_validation": "set by the caller"}),
		):
			rename_patch.execute()
			self.assertEqual(frappe.flags.ignore_route_conflict_validation, "set by the caller")
		self.assertEqual(renamed, [("Course Evaluator", "Evaluator Schedule", True)])
		self.assertFalse(frappe.flags.in_import)


class TestRenameStaffRolesPatch(BaseTestUtils):
	"""Run on stand-in role names: the real roles are already renamed on the test site."""

	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=6)
		self.old, self.new = f"Old Staff {suffix}", f"New Staff {suffix}"
		frappe.get_doc({"doctype": "Role", "role_name": self.old}).insert()
		self.user = self._create_user(f"role-rename-{suffix}@example.com", "Role", "Rename", [self.old])
		add_permission("LMS Batch", self.old)
		self.addCleanup(self.drop_roles)

	def drop_roles(self):
		frappe.set_user("Administrator")
		for role in (self.old, self.new):
			frappe.db.delete("Has Role", {"role": role})
			frappe.db.delete("Custom DocPerm", {"role": role})
			frappe.db.delete("Role", role)

	def run_patch(self):
		with patch.object(rename_staff_roles, "RENAMES", {self.new: ("Missing Role", self.old)}):
			rename_staff_roles.execute()

	def test_holders_and_permissions_follow_the_renamed_role(self):
		self.run_patch()
		self.run_patch()

		self.assertFalse(frappe.db.exists("Role", self.old))
		self.assertEqual(frappe.db.get_value("Role", self.new, "role_name"), self.new)
		self.assertTrue(frappe.db.exists("Has Role", {"parent": self.user.name, "role": self.new}))
		self.assertTrue(frappe.db.exists("Custom DocPerm", {"parent": "LMS Batch", "role": self.new}))
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"role": self.old}))


class TestRepairProgramMemberRowsPatch(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=6)
		self.admin_added = self._user("admin-added")
		self.self_enrolled = self._user("self-enrolled")
		self.twice = self._user("twice")
		self.program = frappe.get_doc(
			{
				"doctype": "LMS Program",
				"title": f"Repair Program {self.hash}",
				"published": 1,
				"program_members": [{"member": self.admin_added}],
			}
		).insert()

	def _user(self, label):
		return self._create_user(
			f"repair-{label}-{self.hash}@example.com", label, "Member", ["LMS Student"]
		).name

	def _seed_row(self, member, parentfield, creation, parent=None, idx=0):
		row = frappe.new_doc("LMS Program Member")
		row.update(
			{
				"parent": parent or self.program.name,
				"parenttype": "LMS Program",
				"parentfield": parentfield,
				"member": member,
				"idx": idx,
			}
		)
		row.db_insert()
		frappe.db.set_value("LMS Program Member", row.name, "creation", creation, update_modified=False)
		return row.name

	def _seed_orphans(self):
		self._seed_row(self.self_enrolled, "members", "2025-09-01 10:00:00")
		oldest = self._seed_row(self.twice, "members", "2025-09-02 10:00:00")
		newer = self._seed_row(self.twice, "program_members", "2025-09-03 10:00:00", idx=2)
		return oldest, newer

	def _rows(self):
		return frappe.get_all(
			"LMS Program Member",
			filters={"parent": self.program.name},
			fields=["name", "member", "parenttype", "parentfield", "idx"],
			order_by="idx asc",
		)

	def test_orphaned_rows_are_repointed_into_the_program(self):
		self._seed_orphans()

		repair_program_member_rows.execute()

		program = frappe.get_doc("LMS Program", self.program.name)
		self.assertEqual(
			sorted(row.member for row in program.program_members),
			sorted([self.admin_added, self.self_enrolled, self.twice]),
		)
		self.assertEqual(program.member_count, 3)
		self.assertEqual({row.parentfield for row in self._rows()}, {"program_members"})


LAUNCH = "Mini Game Giải Ô Chữ (SIze 16_9) - Storyline output/launcher.html"


class TestScormPackageRecords(BaseTestUtils):
	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		instructor = self._create_user(f"spr-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"])
		self.course = self._create_course(title=f"SCORM Migration {hash}", instructor=instructor.name).name
		self._tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self._tmp.cleanup)
		for folder in ("private/files", "public/files", "private/scorm"):
			os.makedirs(os.path.join(self._tmp.name, folder))
		patches = {
			"site_path": patch.object(frappe.local, "site_path", self._tmp.name),
			# The patch commits per chapter; here the test's own rollback undoes it.
			"commit": patch.object(frappe.db, "commit"),
			"rollback": patch.object(frappe.db, "rollback"),
			"enqueue": patch.object(frappe, "enqueue"),
			"print": patch.object(patch_module, "print", create=True),
		}
		for name, patcher in patches.items():
			setattr(self, name, patcher.start())
		self.patchers = patches.values()

	def tearDown(self):
		# Before the savepoint rollback, which needs the real frappe.db.rollback.
		for patcher in self.patchers:
			patcher.stop()
		super().tearDown()

	def _folder(self, name, files):
		for relpath, body in files.items():
			path = os.path.join(self._tmp.name, "private", "scorm", self.course, name, relpath)
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path, "w") as f:
				f.write(body)

	def _chapter(self, title, folder, launch="index.html", zip_file=None, prefix="/scorm"):
		chapter = self._create_chapter(title, self.course)
		path = f"{prefix}/{self.course}/{folder}"
		frappe.db.set_value(
			"Course Chapter",
			chapter.name,
			{
				"is_scorm_package": 1,
				"scorm_package": zip_file,
				"scorm_package_path": path,
				"manifest_file": f"{path}/imsmanifest.xml",
				"launch_file": f"{path}/{launch}",
			},
		)
		return chapter.name

	def _zip_file(self):
		return frappe.get_doc(
			{"doctype": "File", "file_name": "pkg.zip", "is_private": 1, "content": make_package_zip()}
		).insert()

	def _package_of(self, chapter):
		name = frappe.db.get_value("Course Chapter", chapter, "scorm")
		return frappe.get_doc("LMS SCORM Package", name) if name else None

	def test_an_old_folder_moves_into_its_record_with_its_launch_path_as_stored(self):
		launch = f"{LAUNCH}?content=playing"
		self._folder("Test Scorm", {LAUNCH: "<p>vn</p>", "imsmanifest.xml": "<manifest/>"})
		chapter = self._chapter("Test Scorm", "Test Scorm", launch, self._zip_file().name)

		patch_module.execute()

		package = self._package_of(chapter)
		self.assertEqual(package.status, "Ready")
		self.assertEqual(package.launch_path, launch)
		self.assertEqual(package.legacy_path, f"/scorm/{self.course}/Test Scorm")
		self.assertTrue(os.path.isfile(os.path.join(storage.get_package_dir(package.name), LAUNCH)))
		self.assertFalse(
			os.path.exists(os.path.join(storage.get_root(), self.course)), "empty course folder kept"
		)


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

		set_certificate_evaluator_from_evaluation.execute()

		self.assertEqual(frappe.db.get_value("LMS Certificate", certificate.name, "evaluator"), latest)


ASSIGNMENT = "LMS Assignment Submission"


class TestSetSubmissionCourseAndBatchPatch(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		cls.member = cls._create_user(f"scb-m-{suffix}@example.com", "Mia", "Member", ["LMS Student"]).name
		cls.stranger = cls._create_user(f"scb-s-{suffix}@example.com", "Sid", "Stray", ["LMS Student"]).name
		cls.course = cls._create_course(f"SCB Course {suffix}", "Administrator").name
		cls.second_course = cls._create_course(f"SCB Second {suffix}", "Administrator").name
		cls.unplaced_course = cls._create_course(f"SCB Unplaced {suffix}", "Administrator").name
		cls.assignment = cls._create_assignment(f"SCB Assignment {suffix}").name
		cls.exercise = cls._create_programming_exercise(f"SCB Exercise {suffix}").name
		for course in (cls.course, cls.second_course):
			cls._place_in_lesson(course, "LMS Assignment", cls.assignment)
		cls._place_in_lesson(cls.course, "LMS Programming Exercise", cls.exercise)
		cls.batch = cls._create_batch(
			cls.course, instructor="Administrator", title=f"SCB Batch {suffix}", evaluator=None
		)
		cls.batch.append(
			"assessment", {"assessment_type": "LMS Assignment", "assessment_name": cls.assignment}
		)
		cls.batch.save()
		for course in (cls.course, cls.second_course, cls.unplaced_course):
			cls._create_enrollment(cls.member, course)
		cls._create_batch_enrollment(cls.member, cls.batch.name)

	def _submission(self, doctype, member, **values):
		doc = frappe.get_doc({"doctype": doctype, "member": member, **values}).insert()
		# What a row filed before the fields were stamped holds.
		frappe.db.set_value(doctype, doc.name, {"course": None, "batch": None}, update_modified=False)
		return doc.name

	def _scope(self, doctype, name):
		return frappe.db.get_value(doctype, name, ["course", "batch"])

	def test_an_old_row_gets_the_course_and_batch_its_member_reaches_it_through(self):
		name = self._submission(ASSIGNMENT, self.member, assignment=self.assignment, answer="a")
		set_submission_course_and_batch.execute()
		self.assertEqual(self._scope(ASSIGNMENT, name), (self.course, self.batch.name))


class TestShareEnrollmentPatch(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"share-enrollment-patch-instructor@example.com",
			"Instructor",
			"Test",
			["LMS Instructor", "Moderator"],
		)
		cls.course = cls._create_course(
			title="Share Enrollment Patch Course", instructor=cls.instructor.email
		)

	def _enroll_new_student(self, index=0):
		# before_insert now makes the member the owner, so only legacy rows still carry
		# the admin who enrolled them. Recreate one of those.
		student = self._create_user(
			f"share-enrollment-patch-student-{index}@example.com", "Student", "Test", ["LMS Student"]
		)
		enrollment = self._create_enrollment(student.email, self.course.name)
		frappe.db.set_value("LMS Enrollment", enrollment.name, "owner", self.instructor.email)
		return enrollment

	def _shares(self, enrollment):
		return frappe.get_all(
			"DocShare",
			filters={"share_doctype": "LMS Enrollment", "share_name": enrollment.name},
			fields=["user", "read", "write", "notify_by_email"],
		)

	def test_shares_enrollment_created_by_someone_else(self):
		enrollment = self._enroll_new_student()

		share_enrollment.execute()

		self.assertEqual(
			self._shares(enrollment),
			[{"user": enrollment.member, "read": 1, "write": 1, "notify_by_email": 0}],
		)


class TestUsername(BaseTestUtils):
	"""Usernames are public, so they never come from the email."""

	def _new_user(self, first_name: str) -> str:
		email = f"tom.smith.{frappe.generate_hash(length=6)}@example.com"
		return self._create_user(email, first_name, None, ["LMS Student"]).username

	def test_the_patch_gives_a_user_without_a_username_one(self):
		from lms.patches.v2_0 import replace_email_usernames

		user = frappe.db.get_value("User", {"username": self._new_user("Nameless")})
		frappe.db.set_value("User", user, "username", None, update_modified=False)
		replace_email_usernames.execute()
		self.assertTrue(frappe.db.get_value("User", user, "username").startswith("nameless"))


class TestForgetClearedDemoBatch(IntegrationTestCase):
	def test_the_name_of_a_deleted_demo_batch_is_forgotten(self):
		frappe.db.set_default(DEMO_BATCH_KEY, f"gone-{frappe.generate_hash(length=6)}")

		forget_cleared_demo_batch.execute()

		self.assertIsNone(frappe.db.get_default(DEMO_BATCH_KEY))


class TestGrantInstructorPatch(BaseTestUtils):
	"""Evaluators who ran batch work keep it as instructors; graders only stay evaluators."""

	def test_only_evaluators_with_batch_work_become_instructors(self):
		self._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", Role.INSTRUCTOR])
		course = self._create_course(title=f"Grant Course {frappe.generate_hash(length=6)}")
		batch = self._create_batch(
			course.name, title=f"Grant Batch {frappe.generate_hash(length=6)}", evaluator=None
		)
		editor, quiz_owner, grader, self_enrolled = (
			self._create_user_with_other_email(name, [Role.EVALUATOR]).name
			for name in ("Batch Editor", "Quiz Owner", "Only Grader", "Self Enrolled")
		)
		self._create_batch_enrollment(self_enrolled, batch.name).db_set("owner", self_enrolled)
		add_missing_rows("LMS Batch", batch.name, [(editor, EDITOR)])
		quiz = self._create_quiz([], title=f"Grant Quiz {frappe.generate_hash(length=6)}")
		quiz.db_set("owner", quiz_owner)

		users = [editor, quiz_owner, grader, self_enrolled]
		with self.assertQueryCount(1 + len(CREATED_DOCTYPES)):
			self.assertEqual(get_batch_workers(users), {editor, quiz_owner})
		grant_instructor_to_batch_evaluators.execute()
		grant_instructor_to_batch_evaluators.execute()

		self.assertTrue(Member(editor).is_instructor)
		self.assertTrue(Member(quiz_owner).is_instructor)
		self.assertFalse(Member(grader).is_instructor)
		self.assertFalse(Member(self_enrolled).is_instructor)
		self.assertTrue(Member(editor).is_evaluator)


# Guards that existing sites keep quizzes on a pass, as a fresh site's defaults do.
# Added on fix/course-progress-enforcement (no PR yet).
class TestKeepQuizCompletionOnPassingPatch(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.db.delete("Singles", {"doctype": "LMS Settings", "field": ["in", PASSING_FIELDS]})
		frappe.db.set_single_value("LMS Settings", "enforce_quiz_completion", 1)

	def _stored(self):
		stored = frappe.db.get_singles_dict("LMS Settings")
		return {field: value for field, value in stored.items() if field in PASSING_FIELDS}

	def test_unset_switches_are_turned_on_once(self):
		keep_quiz_completion_on_passing.execute()
		keep_quiz_completion_on_passing.execute()
		self.assertEqual(
			self._stored(), {"enforce_quiz_passing": "1", "enforce_open_ended_quiz_passing": "1"}
		)
