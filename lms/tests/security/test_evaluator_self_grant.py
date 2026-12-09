import frappe
import frappe.share
from frappe.client import delete as client_delete
from frappe.client import insert as client_insert
from frappe.client import set_value as client_set_value

from lms.lms.doctype.evaluator_schedule.evaluator_schedule import save_evaluator_availability
from lms.lms.test_helpers import BaseTestUtils

# The roles a self-signup account can end up holding without an administrator ever
# opening the Role Permissions Manager. Neither may administer evaluators.
SELF_SERVICE_ROLES = ("course_creator", "batch_evaluator")


def _ensure_user(email, first_name, roles):
	"""`throttle_user_creation` returns early under `in_import`, so a rerun never
	spends the 60-users-an-hour quota. Fixtures outlive a run, and a test may have
	stripped a role, so an existing one gets its roles put back."""
	if frappe.db.exists("User", email):
		user = frappe.get_doc("User", email)
		missing = [r for r in roles if r not in {d.role for d in user.roles}]
		if missing:
			user.add_roles(*missing)
		return

	user = frappe.new_doc("User")
	user.update(
		{
			"email": email,
			"first_name": first_name,
			"user_type": "Website User",
			"send_welcome_email": False,
		}
	)
	for role in roles:
		user.append("roles", {"role": role})

	original_in_import = frappe.flags.in_import
	frappe.flags.in_import = True
	try:
		user.insert(ignore_permissions=True)
	finally:
		frappe.flags.in_import = original_in_import


class TestEvaluatorSelfGrant(BaseTestUtils):
	"""Neither self-service role may create, change or delete another person's
	`Evaluator Schedule` row, and no save of one touches roles."""

	USERS = {
		"course_creator": ("self-grant-cc@example.com", ["LMS Instructor"]),
		"batch_evaluator": ("self-grant-be@example.com", ["LMS Evaluator"]),
		"moderator": ("self-grant-mod@example.com", ["Moderator"]),
		"student": ("self-grant-stu@example.com", ["LMS Student"]),
		# Never mentioned by the actor under test: the point of the escalation is
		# that a role can grant standing to someone it has nothing to do with.
		"outsider": ("self-grant-outsider@example.com", ["LMS Student"]),
		# Owns an Evaluator Schedule row, so write/delete/share have a target.
		"target_evaluator": ("self-grant-target@example.com", ["LMS Evaluator"]),
	}

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for attr, (email, roles) in cls.USERS.items():
			_ensure_user(email, attr, roles)
			setattr(cls, attr, email)

	@classmethod
	def tearDownClass(cls):
		for email, _roles in cls.USERS.values():
			if frappe.db.exists("Evaluator Schedule", email):
				# nosemgrep: lms-unjustified-ignore-permissions - test fixture reset
				frappe.delete_doc("Evaluator Schedule", email, force=True, ignore_permissions=True)
		super().tearDownClass()

	def setUp(self):
		super().setUp()
		for email, _roles in self.USERS.values():
			if frappe.db.exists("Evaluator Schedule", email):
				# nosemgrep: lms-unjustified-ignore-permissions - test fixture reset
				frappe.delete_doc("Evaluator Schedule", email, force=True, ignore_permissions=True)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture: the target's schedule the cases act on
		frappe.get_doc({"doctype": "Evaluator Schedule", "evaluator": self.target_evaluator}).insert(
			ignore_permissions=True
		)

	def _as(self, role_key):
		frappe.set_user(getattr(self, role_key))

	def test_the_shipped_docperms_grant_these_roles_nothing(self):
		"""The DocPerm table *is* the authorization here, so assert it directly. Records
		are named by user ID, so the Link pickers search through search_evaluators."""
		granted = {
			perm.role: {p for p in ("read", "write", "create", "delete", "share") if perm.get(p)}
			for perm in frappe.get_meta("Evaluator Schedule").permissions
		}
		self.assertNotIn("LMS Evaluator", granted)
		self.assertNotIn("LMS Instructor", granted)
		self.assertEqual(granted["Moderator"], {"read", "write", "create", "delete", "share"}, "the control")

	def test_neither_role_may_create_a_course_evaluator_row(self):
		for role_key in SELF_SERVICE_ROLES:
			with self.subTest(role=role_key):
				self._as(role_key)
				self.assertFalse(frappe.has_permission("Evaluator Schedule", "create"))
				with self.assertRaises(frappe.PermissionError):
					frappe.get_doc(
						{"doctype": "Evaluator Schedule", "evaluator": getattr(self, role_key)}
					).insert()

	def test_neither_role_may_create_one_through_the_rest_api(self):
		"""`frappe.client.insert` is what `POST /api/resource/Evaluator Schedule`
		calls. The single-doc path and this one fail apart when a check lives in
		the wrong place, so both are asserted."""
		for role_key in SELF_SERVICE_ROLES:
			with self.subTest(role=role_key):
				self._as(role_key)
				with self.assertRaises(frappe.PermissionError):
					client_insert({"doctype": "Evaluator Schedule", "evaluator": self.outsider})

	def test_a_refused_insert_grants_the_outsider_no_role(self):
		"""The escalation itself: inserting a row for an unrelated user used to hand
		that user the `LMS Evaluator` role, because every save ran an on_update grant."""
		self.assertFalse(frappe.db.exists("Has Role", {"parent": self.outsider, "role": "LMS Evaluator"}))
		self._as("batch_evaluator")
		with self.assertRaises(frappe.PermissionError):
			client_insert({"doctype": "Evaluator Schedule", "evaluator": self.outsider})
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("Has Role", {"parent": self.outsider, "role": "LMS Evaluator"}))

	def test_a_permitted_insert_grants_no_role_either(self):
		"""The role owns "is an evaluator"; the schedule is plain data."""
		self._as("moderator")
		client_insert({"doctype": "Evaluator Schedule", "evaluator": self.outsider})
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("Has Role", {"parent": self.outsider, "role": "LMS Evaluator"}))

	def test_neither_role_may_write_another_evaluators_row(self):
		for role_key in SELF_SERVICE_ROLES:
			with self.subTest(role=role_key):
				self._as(role_key)
				self.assertFalse(
					frappe.has_permission("Evaluator Schedule", "write", doc=self.target_evaluator)
				)
				with self.assertRaises(frappe.PermissionError):
					client_set_value(
						"Evaluator Schedule", self.target_evaluator, "unavailable_from", "2030-01-01"
					)
		frappe.set_user("Administrator")
		self.assertIsNone(
			frappe.db.get_value("Evaluator Schedule", self.target_evaluator, "unavailable_from")
		)

	def test_neither_role_may_delete_another_evaluators_row(self):
		for role_key in SELF_SERVICE_ROLES:
			with self.subTest(role=role_key):
				self._as(role_key)
				with self.assertRaises(frappe.PermissionError):
					client_delete("Evaluator Schedule", self.target_evaluator)
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Evaluator Schedule", self.target_evaluator))
		self.assertTrue(
			frappe.db.exists("Has Role", {"parent": self.target_evaluator, "role": "LMS Evaluator"})
		)

	def test_neither_role_may_share_their_way_back_to_write(self):
		"""`share` survives a `write` removal and grants `write` back through a
		DocShare, so it has to go with the rest."""
		for role_key in SELF_SERVICE_ROLES:
			with self.subTest(role=role_key):
				self._as(role_key)
				with self.assertRaises(frappe.PermissionError):
					frappe.share.add(
						"Evaluator Schedule", self.target_evaluator, getattr(self, role_key), write=1, share=1
					)

	def test_neither_role_lists_evaluator_records(self):
		"""Their names are user IDs, the email on older sites."""
		for role_key in SELF_SERVICE_ROLES:
			with self.subTest(role=role_key), self.assertRaises(frappe.PermissionError):
				self._as(role_key)
				frappe.get_list("Evaluator Schedule", pluck="name")

	def test_a_moderator_may_still_administer_evaluators(self):
		self._as("moderator")
		client_set_value("Evaluator Schedule", self.target_evaluator, "unavailable_from", "2030-01-01")
		self.assertEqual(
			frappe.db.get_value("Evaluator Schedule", self.target_evaluator, "unavailable_from"),
			frappe.utils.getdate("2030-01-01"),
		)
		client_delete("Evaluator Schedule", self.target_evaluator)
		self.assertFalse(frappe.db.exists("Evaluator Schedule", self.target_evaluator))

	def test_an_evaluator_may_still_set_up_their_own_availability(self):
		"""The supported path. `lms.lms.doctype.evaluator_schedule.evaluator_schedule.save_evaluator_availability` provisions the
		caller's own row with `ignore_permissions` behind `enforce_evaluator_access`,
		so it never depended on the DocPerm this change removed."""
		self._as("batch_evaluator")
		save_evaluator_availability([{"day": "Monday", "start_time": "10:00:00", "end_time": "11:00:00"}])
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Evaluator Schedule", self.batch_evaluator))

	def test_a_student_and_a_guest_are_still_refused_everything(self):
		"""Neither `LMS Student` nor `Guest` ever held anything here. Asserted so
		the removal above cannot be read as having introduced the refusal."""
		for user in (self.student, "Guest"):
			frappe.set_user(user)
			for ptype in ("create", "write", "delete", "share", "read"):
				with self.subTest(user=user, ptype=ptype):
					self.assertFalse(frappe.has_permission("Evaluator Schedule", ptype))
