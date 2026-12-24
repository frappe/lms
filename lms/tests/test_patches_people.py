"""Data patches about users, roles and evaluators."""

from unittest.mock import patch

import frappe
from frappe.permissions import add_permission
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime, nowdate

from lms.lms import docperm_shadow
from lms.lms.certificates.issuing import get_default_certificate_template
from lms.lms.people import EDITOR, add_missing_rows, get_active_graders
from lms.lms.roles import Member, Role
from lms.patches.v2_0 import (
	create_evaluator_schedules,
	grant_instructor_to_batch_evaluators,
	move_evaluator_fields_to_people,
	remove_learner_shares,
	rename_staff_roles,
	revoke_learner_docperms,
	set_certificate_evaluator_from_evaluation,
)
from lms.patches.v2_0 import rename_evaluator_schedule_doctypes as rename_patch
from lms.patches.v2_0.grant_instructor_to_batch_evaluators import CREATED_DOCTYPES, get_batch_workers
from lms.tests.test_helpers import BaseTestUtils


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

		portal_role = "LMS Test Portal Role"
		frappe.get_doc({"doctype": "Role", "role_name": portal_role, "desk_access": 0}).insert(
			ignore_if_duplicate=True
		)
		learner = self.new_user(f"{frappe.generate_hash(length=8)}@example.com")
		portal_user = self.new_user(f"{frappe.generate_hash(length=8)}@example.com", portal_role)
		staff = self.new_user(f"{frappe.generate_hash(length=8)}@example.com", Role.INSTRUCTOR)
		desk_user = self.new_user(f"{frappe.generate_hash(length=8)}@example.com", "Website Manager")
		users = (learner, portal_user, staff, desk_user)
		for user in users:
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
			for user in users
		}
		self.assertEqual(rows[learner.name], {"user_type": "System User", "default_app": "lms"})
		# Another app's portal user is a System User too, as their roles say, and keeps where they land.
		self.assertEqual(rows[portal_user.name], {"user_type": "System User", "default_app": None})
		self.assertEqual(rows[staff.name], {"user_type": "System User", "default_app": None})
		self.assertEqual(rows[desk_user.name], {"user_type": "Website User", "default_app": None})
		for user in (learner, portal_user):
			self.assertEqual(
				frappe.db.get_value("Notification Settings", user.name, "enable_email_event_reminders"), 0
			)


class TestRefreshUsernameCopies(BaseTestUtils):
	def test_the_enrollment_takes_the_users_current_username(self):
		from lms.patches.v2_0 import refresh_username_copies

		learner = self._create_user_with_other_email("Copy", [Role.STUDENT])
		instructor = self._create_user_with_other_email("Copy Teacher", [Role.INSTRUCTOR])
		course = self._create_course(f"Copies {frappe.generate_hash(length=6)}", instructor=instructor.name)
		enrollment = self._create_enrollment(learner.name, course.name)
		frappe.db.set_value("LMS Enrollment", enrollment.name, "member_username", "stale-name")

		refresh_username_copies.execute()

		self.assertEqual(
			frappe.db.get_value("LMS Enrollment", enrollment.name, "member_username"), learner.username
		)


class TestLearnerRestOffPatches(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.learner = cls._create_user("rest-off-learner@example.com", "Rest", "Learner", [Role.STUDENT])
		cls.staff = cls._create_user("rest-off-staff@example.com", "Rest", "Staff", [Role.INSTRUCTOR])
		cls.desk_user = cls._create_user("rest-off-desk@example.com", "Rest", "Desk", ["Website Manager"])

	def test_learner_and_everyone_shares_go_and_staff_shares_stay(self):
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture
		source = frappe.get_doc({"doctype": "LMS Source", "source": "rest-off-source"}).insert(
			ignore_permissions=True, ignore_if_duplicate=True
		)
		for user, everyone in (
			(self.learner.name, 0),
			(self.staff.name, 0),
			(self.desk_user.name, 0),
			(None, 1),
		):
			frappe.share.add_docshare(
				"LMS Source", source.name, user, everyone=everyone, flags={"ignore_share_permission": True}
			)

		remove_learner_shares.execute()

		shares = frappe.get_all(
			"DocShare", {"share_doctype": "LMS Source", "share_name": source.name}, ["user", "everyone"]
		)
		self.assertEqual(
			sorted((row.user, row.everyone) for row in shares),
			sorted([(self.staff.name, 0), (self.desk_user.name, 0)]),
		)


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
			patch.object(rename_patch, "name_by_evaluator"),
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

	def test_a_role_that_exists_under_both_names_stops_the_rename_and_says_what_to_do(self):
		frappe.get_doc({"doctype": "Role", "role_name": self.new}).insert()

		with self.assertRaisesRegex(
			frappe.ValidationError, f"Rename {self.old} to {self.new} and tick Merge, or delete {self.new}"
		):
			self.run_patch()

		self.assertTrue(frappe.db.exists("Role", self.old))


class TestCustomDocPermRows(BaseTestUtils):
	"""A site with Custom DocPerm rows on LMS Quiz, whose shipped rows are Instructor rwcd,
	Evaluator rwcd and Moderator rwcd."""

	def setUp(self):
		super().setUp()
		frappe.db.delete("Custom DocPerm", {"parent": "LMS Quiz"})
		self.addCleanup(frappe.db.delete, "Custom DocPerm", {"parent": "LMS Quiz"})
		self.addCleanup(frappe.clear_cache, doctype="LMS Quiz")

	def add_row(self, role, **rights):
		frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": "LMS Quiz",
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": role,
				"permlevel": 0,
				**rights,
			}
		).insert()

	def test_the_warning_names_roles_that_lose_or_gain_rights_and_learner_rows(self):
		self.add_row(Role.INSTRUCTOR, read=1, write=1, create=1, delete=0)
		self.add_row(Role.EVALUATOR, read=1, write=1, create=1, delete=1, amend=1)
		self.add_row(Role.STUDENT, read=1)

		drift = docperm_shadow.get_permlevel_zero_drift()["LMS Quiz"]

		self.assertEqual(
			drift,
			[
				"LMS Evaluator gains amend",
				"LMS Instructor loses delete",
				"Moderator loses read, write, create, delete",
			],
		)
		self.assertIn("LMS Quiz", docperm_shadow.get_doctypes_with_learner_rows())

	def test_revoking_learner_rows_copies_them_to_staff_the_set_lacks(self):
		self.add_row(Role.INSTRUCTOR, read=1)
		self.add_row(Role.STUDENT, read=1)

		revoke_learner_docperms.execute()

		roles = frappe.get_all("Custom DocPerm", {"parent": "LMS Quiz", "permlevel": 0}, pluck="role")
		self.assertNotIn(Role.STUDENT, roles)
		self.assertEqual(roles.count(Role.INSTRUCTOR), 1)
		self.assertIn(Role.MODERATOR, roles)
		self.assertIn(Role.EVALUATOR, roles)

	def test_a_customised_set_gets_the_evaluator_rows_it_lacks(self):
		from lms.patches.v2_0 import add_evaluator_rows_to_custom_assessment_perms

		evaluator = self._user("Custom Set Evaluator", Role.EVALUATOR)
		self.add_row(Role.INSTRUCTOR, read=1, write=1, create=1)
		self.add_row(Role.STUDENT, read=1)
		self.assertFalse(frappe.has_permission("LMS Quiz", "create", user=evaluator))

		# In patches.txt order: the learner row must not stand in for the Evaluator's own.
		with open(frappe.get_app_path("lms", "patches.txt")) as patches:
			lines = patches.read().split()
		for step in sorted(
			(add_evaluator_rows_to_custom_assessment_perms, revoke_learner_docperms),
			key=lambda module: lines.index(module.__name__),
		):
			step.execute()

		frappe.clear_cache(doctype="LMS Quiz")
		self.assertTrue(frappe.has_permission("LMS Quiz", "create", user=evaluator))

	def test_a_role_someone_holds_without_lms_student_gets_no_copy(self):
		user = self._user("No Student", Role.INSTRUCTOR)
		frappe.db.delete("Has Role", {"parent": user, "role": Role.STUDENT})
		self.add_row(Role.STUDENT, read=1)

		revoke_learner_docperms.execute()

		roles = frappe.get_all("Custom DocPerm", {"parent": "LMS Quiz", "permlevel": 0}, pluck="role")
		self.assertNotIn(Role.INSTRUCTOR, roles)
		self.assertFalse(frappe.has_permission("LMS Quiz", "read", user=user))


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


class TestGrantInstructorPatch(BaseTestUtils):
	"""Evaluators who ran batch work keep it as instructors; graders and quiz authors stay evaluators."""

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
			self.assertEqual(get_batch_workers(users), {editor})
		grant_instructor_to_batch_evaluators.execute()
		grant_instructor_to_batch_evaluators.execute()

		self.assertTrue(Member(editor).is_instructor)
		self.assertFalse(Member(quiz_owner).is_instructor)
		self.assertFalse(Member(grader).is_instructor)
		self.assertFalse(Member(self_enrolled).is_instructor)
		self.assertTrue(Member(editor).is_evaluator)
