import json
from unittest.mock import patch

import frappe
import frappe.client
from frappe.core.doctype.activity_log.activity_log import ActivityLog
from frappe.core.doctype.user.user import change_password
from frappe.deferred_insert import insert_record
from frappe.permissions import add_user_permission
from frappe.utils import getdate, set_request

from lms.install import give_user_list_permission
from lms.lms.doctype.lms_badge.lms_badge import assign_badge
from lms.lms.doctype.lms_settings.lms_settings import set_disable_signup
from lms.lms.evaluations.availability import search_evaluators
from lms.lms.learner_access import get_names_for_mentions
from lms.lms.profile import calculate_current_streak, get_profile_details
from lms.lms.roles import Member, Role
from lms.lms.users.members import add_member, get_member, get_members
from lms.lms.users.people_search import get_people_details, search_people, search_users_by_role
from lms.lms.users.search import search_user_ids, search_users, user_query
from lms.lms.users.signup import MIN_USERNAME_LENGTH, on_login, sign_up, validate_signup_form
from lms.patches.v2_0.limit_moderator_user_access import execute as limit_moderator_user_access
from lms.tests.test_helpers import BaseTestUtils

OUTGOING = "frappe.email.doctype.email_account.email_account.EmailAccount.find_default_outgoing"


class TestSignupReplies(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.hash = hash
		cls.enabled = cls._create_user(f"su-enabled-{hash}@example.com", "Ena", "Bled", ["LMS Student"]).name
		cls.disabled = cls._create_user(
			f"su-disabled-{hash}@example.com", "Dis", "Abled", ["LMS Student"]
		).name
		frappe.db.set_value("User", cls.disabled, "enabled", 0)

	def setUp(self):
		super().setUp()
		self._set_signup_disabled(0)
		frappe.set_user("Guest")
		patcher = patch.object(ActivityLog, "deferred_insert", autospec=True)
		self.log = patcher.start()
		self.addCleanup(patcher.stop)

	def _set_signup_disabled(self, value):
		frappe.db.set_single_value("Website Settings", "disable_signup", value)
		frappe.clear_document_cache("Website Settings", "Website Settings")
		frappe.client_cache.delete_value(
			frappe.get_document_cache_key("Website Settings", "Website Settings")
		)
		# get_website_settings keeps its own copy for the life of the process.
		if hasattr(frappe.local, "website_settings"):
			del frappe.local.website_settings

	def _sign_up(self, email):
		return sign_up(email, "Some One", True, "")

	def _replies(self):
		return {
			"new": self._sign_up(f"su-new-{frappe.generate_hash(length=6)}@example.com"),
			"registered": self._sign_up(self.enabled),
			"registered, with a space": self._sign_up(f" {self.enabled.upper()}"),
			"disabled": self._sign_up(self.disabled),
		}

	def test_a_moderator_closes_sign_up_and_a_learner_may_not(self):
		moderator = self._create_user(f"su-mod-{self.hash}@example.com", "Mod", "Erator", ["Moderator"]).name
		frappe.set_user(self.enabled)
		self.assertRaises(frappe.PermissionError, set_disable_signup, True)
		frappe.set_user(moderator)
		set_disable_signup(True)
		self.assertEqual(frappe.db.get_single_value("Website Settings", "disable_signup"), 1)

	def test_every_address_gets_the_same_reply_with_mail(self):
		with patch(OUTGOING, return_value=frappe._dict(name="Outgoing")), patch("frappe.sendmail"):
			replies = self._replies()
		self.assertEqual(len(set(replies.values())), 1, replies)
		self.assertEqual(replies["new"][0], 1)

	def test_a_refused_form_is_refused_whatever_the_address(self):
		for name, category in (("", ""), (" ", ""), ("x" * 131, ""), ("Some One", "No Such Category")):
			for email in (self.enabled, f"su-new-{frappe.generate_hash(length=6)}@example.com"):
				with self.subTest(name=name, email=email), self.assertRaises(frappe.ValidationError):
					sign_up(email, name, True, category)

	def test_two_people_with_the_longest_name_can_sign_up(self):
		for _ in range(2):
			email = f"su-long-{frappe.generate_hash(length=6)}@example.com"
			sign_up(email, "x" * 130, True, "")
			self.assertTrue(frappe.db.exists("User", {"email": email}))

	def test_a_site_without_a_blank_category_does_not_require_one(self):
		with patch.object(type(frappe.get_meta("User")), "get_options", return_value="Student\nTeacher"):
			self.assertEqual(validate_signup_form("Some One", ""), "Some One")
			with self.assertRaises(frappe.ValidationError):
				validate_signup_form("Some One", "No Such Category")

	def test_an_existing_address_gets_no_mail_and_no_new_user(self):
		before = frappe.db.count("User")
		with (
			patch(OUTGOING, return_value=frappe._dict(name="Outgoing")),
			patch("frappe.sendmail") as sendmail,
		):
			self._sign_up(self.enabled)
			self._sign_up(self.disabled)
		sendmail.assert_not_called()
		self.assertEqual(frappe.db.count("User"), before)

	def _as_request(self) -> None:
		"""The limiter counts only inside a request; a sign-up page call is one."""
		set_request(method="POST", path="/api/method/lms.lms.users.signup.sign_up")
		self.addCleanup(delattr, frappe.local, "request")
		patcher = patch.object(frappe.local, "request_ip", f"10.0.0.{frappe.generate_hash(length=6)}")
		patcher.start()
		self.addCleanup(patcher.stop)

	def _logged(self, *emails):
		"""The entries that signing up `emails` puts in the Activity Log, refusals included."""
		for email in emails:
			try:
				self._sign_up(email)
			except frappe.ValidationError:
				pass
		return [call.args[0] for call in self.log.call_args_list]

	def test_an_address_signs_up_ten_times_an_hour(self):
		"""Nothing of the limit is patched: version-16 once read it from a field it does not have."""
		self._as_request()
		with patch(OUTGOING, return_value=None):
			for _attempt in range(10):
				self._sign_up(self.enabled)
			new = f"su-late-{frappe.generate_hash(length=6)}@example.com"
			# The same answer for both, or the limit would tell which address has an account.
			for email in (self.enabled, new):
				with self.subTest(email=email), self.assertRaises(frappe.RateLimitExceededError):
					self._sign_up(email)

	def test_refused_sign_ups_count_as_attempts(self):
		self._as_request()
		self._set_signup_disabled(1)
		for _attempt in range(30):
			with self.assertRaisesRegex(frappe.ValidationError, "disabled"):
				self._sign_up(self.enabled)
		with self.assertRaises(frappe.RateLimitExceededError):
			self._sign_up(self.enabled)

	def test_a_site_can_raise_the_limit(self):
		self._as_request()
		with patch(OUTGOING, return_value=None), patch.dict(frappe.local.conf, lms_signups_per_hour=11):
			for _attempt in range(11):
				self._sign_up(self.enabled)
			with self.assertRaises(frappe.RateLimitExceededError):
				self._sign_up(self.enabled)

	def test_sign_ups_are_logged_with_the_address(self):
		self._as_request()
		email = f"su-logged-{frappe.generate_hash(length=6)}@example.com"
		with patch(OUTGOING, return_value=None):
			new, existing = self._logged(email, self.enabled)
		self.assertEqual((new.status, existing.status), ("Success", "Failed"))
		self.assertEqual(new.user, frappe.db.get_value("User", {"email": email}))
		self.assertEqual(new.ip_address, frappe.local.request_ip)

	def test_a_queued_entry_can_be_saved(self):
		"""The scheduler only writes to a log file when it cannot save one."""
		self._as_request()
		with patch(OUTGOING, return_value=None):
			(entry,) = self._logged(self.enabled)
		row = json.loads(frappe.as_json(entry.get_valid_dict(convert_dates_to_str=True, ignore_virtual=True)))
		frappe.set_user("Administrator")
		self.assertTrue(insert_record(row, "Activity Log"))
		(saved,) = frappe.get_all(
			"Activity Log", {"ip_address": frappe.local.request_ip}, ["name", "user", "status"]
		)
		self.addCleanup(frappe.delete_doc, "Activity Log", saved.name, force=True)
		self.assertEqual((saved.user, saved.status), (self.enabled, "Failed"))

	def test_a_refusal_is_logged_without_the_email(self):
		self._as_request()
		self._set_signup_disabled(1)
		(entry,) = self._logged("someone@example.com")
		self.assertEqual(entry.status, "Failed")
		self.assertIn("s***@example.com: Sign Up is disabled", entry.subject)

	def test_a_malformed_email_is_refused_uncounted_and_masked(self):
		self._as_request()
		quoted = f"o'neil{frappe.generate_hash(length=6)}@example"
		with patch(OUTGOING, return_value=None):
			for email in (quoted, "Jane <jane@example>") * 5:
				(*_, entry) = self._logged(email)
				self.assertEqual(entry.status, "Failed")
				self.assertNotIn("neil", entry.subject)
				self.assertNotIn("jane", entry.subject)
			self.assertEqual(self._sign_up(self.enabled)[0], 2)

	def test_a_malformed_redirect_is_refused_whatever_the_address(self):
		self._as_request()
		for email in (self.enabled, f"su-new-{frappe.generate_hash(length=6)}@example.com"):
			with self.subTest(email=email), patch(OUTGOING, return_value=None):
				with self.assertRaises(ValueError):
					sign_up(email, "Some One", True, "", redirect_to="http://[")

	def test_a_sign_up_that_loses_the_race_gets_the_same_reply(self):
		"""The lookup misses the winner, so Frappe's own insert refuses this one: by the
		user ID where that is the email, by the email's unique index where it is random."""
		self._as_request()
		email_as_id = "frappe.core.doctype.user.user.email_as_user_id_in_tests"
		for ids in ("email", "random"):
			email = f"su-race-{frappe.generate_hash(length=6)}@example.com"
			with (
				self.subTest(ids=ids),
				patch(OUTGOING, return_value=None),
				patch(email_as_id, return_value=ids == "email"),
			):
				won = self._sign_up(email)
				frappe.clear_messages()
				with patch("frappe.db.get", return_value=None), patch("frappe.db.rollback"):
					self.assertEqual(self._sign_up(email), won)
				self.assertFalse(frappe.get_message_log())
				entry = self.log.call_args.args[0]
				self.assertEqual(
					(entry.status, entry.subject),
					("Failed", "Sign-up refused: the address has an account"),
				)

	def test_frappes_own_sign_up_is_this_one(self):
		"""The limits, the log and the reply would otherwise not hold for a direct call."""
		for path in ("frappe.core.doctype.user.user.sign_up", "frappe.core.doctype.user.test_user.sign_up"):
			self.assertEqual(frappe.override_whitelisted_method(path), f"{sign_up.__module__}.sign_up")
		self._as_request()
		email = f"su-core-{frappe.generate_hash(length=6)}@example.com"
		with patch(OUTGOING, return_value=None):
			sign_up(email=email, full_name="Some One", redirect_to="/courses")
		user = frappe.db.get_value("User", {"email": email})
		self.addCleanup(frappe.cache.hdel, "redirect_after_login", user)
		self.assertTrue(frappe.cache.hget("redirect_after_login", user).endswith("/courses"))

	def test_the_limit_is_logged_once_an_hour_for_each_address(self):
		self._as_request()
		with patch(OUTGOING, return_value=None):
			entries = self._logged(*[self.enabled] * 20)
		self.assertEqual(len(entries), 11)

	def test_sign_up_is_rate_limited_per_minute(self):
		"""The limiter counts only inside a request; a sign-up page call is one."""
		if not frappe.get_meta("Website Settings").has_field("max_signups_per_minute"):
			self.skipTest("Frappe v16 has no per-minute sign-up setting")
		frappe.db.set_single_value("Website Settings", "max_signups_per_minute", 2)
		frappe.clear_document_cache("Website Settings", "Website Settings")
		set_request(method="POST", path="/api/method/lms.lms.users.signup.sign_up")
		self.set_request_ip(f"10.0.0.{frappe.generate_hash(length=2)}")
		try:
			with patch(OUTGOING, return_value=None):
				self._sign_up(self.enabled)
				self._sign_up(self.enabled)
				# The decorator's own error, or the global limiter's, whichever trips.
				with self.assertRaises((frappe.RateLimitExceededError, frappe.TooManyRequestsError)):
					self._sign_up(self.enabled)
		finally:
			del frappe.local.request


class TestUsername(BaseTestUtils):
	"""Usernames are public, so they never come from the email."""

	def _new_user(self, first_name: str) -> str:
		email = f"tom.smith.{frappe.generate_hash(length=6)}@example.com"
		return self._create_user(email, first_name, None, ["LMS Student"]).username

	def test_a_short_name_gets_a_padded_username_not_the_email(self):
		first, second = self._new_user("Al"), self._new_user("Al")
		for username in (first, second):
			self.assertGreaterEqual(len(username), MIN_USERNAME_LENGTH)
			self.assertTrue(username.startswith("al"))
			self.assertNotIn("example", username)
		self.assertNotEqual(first, second)


class TestUserIdNotEmail(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor"])
		self.learner = self._create_user_with_other_email("Learner", ["LMS Student"])
		self.instructor = self._create_user_with_other_email("Teacher", ["LMS Instructor"])
		self.course = self._create_course(
			title=f"UID Course {frappe.generate_hash(length=6)}", instructor=self.instructor.name
		)
		self.assertNotEqual(self.learner.name, self.learner.email)

	def test_add_member_refuses_an_email_an_existing_user_holds(self):
		frappe.set_user("frappe@example.com")
		with self.assertRaises(frappe.DuplicateEntryError):
			add_member(self.learner.email, first_name="Again")

	def test_login_by_email_resolves_to_the_user_id(self):
		login_manager = frappe._dict(user=self.learner.email)
		on_login(login_manager)
		self.assertEqual(login_manager.user, self.learner.name)


class TestModeratorUserAccess(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.hash = hash
		cls.moderator = cls._create_user(f"muamod-{hash}@example.com", "Mo", "Derator", ["Moderator"])
		cls.creator = cls._create_user(f"muacc-{hash}@example.com", "Cy", "Creator", ["LMS Instructor"])
		cls.admin = cls._create_user(
			f"muasm-{hash}@example.com", "Sam", "Manager", ["System Manager"], user_type="System User"
		)

	def setUp(self):
		# Inside the per-test savepoint, so the grant never outlives the test.
		super().setUp()
		# What earlier installs left on a site, so the tests see the same grant.
		give_user_list_permission()
		frappe.db.set_value(
			"Custom DocPerm",
			{"parent": "User", "role": "Moderator", "permlevel": 0},
			{"write": 1, "create": 1},
		)
		limit_moderator_user_access()

	def tearDown(self):
		super().tearDown()
		# The rollback restores the rows; drop the permissions cached from them.
		frappe.clear_cache(doctype="User")

	def test_a_moderator_cannot_change_a_system_managers_password(self):
		frappe.set_user(self.moderator.name)
		with self.assertRaises(frappe.PermissionError):
			change_password(self.admin.name, "Another-Pass-2026!")

	def test_a_moderator_adds_a_learner(self):
		frappe.set_user(self.moderator.name)
		email = f"muanew-{self.hash}@example.com"
		member = add_member(email, "Nia", "New")

		self.assertEqual(member["name"], email)
		self.assertEqual(Member(email).lms_roles, [Role.STUDENT])
		self.assertTrue(Member(email).is_learner_only)


class TestProfileDetails(BaseTestUtils):
	USERS = {
		"member": ("profile-member@example.com", ["LMS Student"], "profilemember"),
		"roleless": ("profile-roleless@example.com", [], "profileroleless"),
		"moderator": ("profile-moderator@example.com", ["Moderator"], "profilemoderator"),
		"admin": ("profile-admin@example.com", ["System Manager", "LMS Student"], "profileadmin"),
	}

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		original_in_import = frappe.flags.in_import
		frappe.flags.in_import = True
		try:
			for attr, (email, roles, username) in cls.USERS.items():
				# nosemgrep: lms-exists-then-insert - test fixture; a duplicate fails on the primary key
				if not frappe.db.exists("User", email):
					user = frappe.new_doc("User")
					user.update(
						{
							"email": email,
							"first_name": attr,
							"username": username,
							"user_type": "Website User",
							"send_welcome_email": False,
						}
					)
					for role in roles:
						user.append("roles", {"role": role})
					# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
					user.insert(ignore_permissions=True)
				if not roles:
					frappe.db.delete("Has Role", {"parent": email})
					frappe.clear_cache(user=email)
				frappe.db.set_value("User", email, "username", username, update_modified=False)
				setattr(cls, attr, frappe._dict(email=email, username=username))
		finally:
			frappe.flags.in_import = original_in_import

	def setUp(self):
		super().setUp()
		self.original_user = frappe.session.user
		self.addCleanup(self._restore_user)

	def _restore_user(self):
		frappe.session.user = self.original_user

	def test_unknown_username_does_not_leak_existence_to_a_roleless_caller(self):
		frappe.session.user = self.roleless.email

		with self.assertRaises(frappe.PermissionError):
			get_profile_details(self.member.username)
		with self.assertRaises(frappe.PermissionError):
			get_profile_details("no-such-username-at-all")

	def test_student_does_not_see_privileged_roles_of_other_user(self):
		frappe.session.user = self.member.email
		details = get_profile_details(self.admin.username)
		self.assertNotIn("System Manager", details.roles)
		# LMS-facing roles the UI needs are still exposed.
		self.assertIn("LMS Student", details.roles)


class TestLMSBadge(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=6)
		cls.student = cls._create_user(f"badge-{cls.hash}@example.com", "Bea", "Student", ["LMS Student"])

	def setUp(self):
		super().setUp()
		# The badge map lives in redis, so it outlives the rolled-back badges of each test.
		frappe.cache_manager.clear_doctype_map("LMS Badge", "ToDo")
		self.addCleanup(frappe.cache_manager.clear_doctype_map, "LMS Badge", "ToDo")

	def _create_badge(self, title, event, condition, **extra):
		badge = frappe.get_doc(
			{
				"doctype": "LMS Badge",
				"title": f"{title} {self.hash} {frappe.generate_hash(length=4)}",
				"event": event,
				"reference_doctype": "ToDo",
				"user_field": "allocated_to",
				"condition": condition,
				"image": "/assets/lms/images/badge.png",
				"description": "A badge for testing automatic awards",
				"enabled": 1,
				**extra,
			}
		)
		# nosemgrep: lms-unjustified-ignore-permissions - fixture seeding, not the permission under test
		badge.insert(ignore_permissions=True)
		return badge

	def _save_todo_as_student(self, **values):
		frappe.set_user(self.student.name)
		try:
			todo = frappe.get_doc({"doctype": "ToDo", "allocated_to": self.student.name, **values})
			todo.insert()
			return todo
		finally:
			frappe.set_user("Administrator")

	def _assignments(self, badge):
		return frappe.db.count("LMS Badge Assignment", {"badge": badge.name, "member": self.student.name})

	def test_a_badge_given_by_hand_goes_out_per_record_unless_granted_only_once(self):
		description = f"Badge {self.hash}"
		for _ in range(2):
			self._save_todo_as_student(description=description)
		condition = json.dumps({"description": description})
		for once, awards in ((0, 2), (1, 1)):
			badge = self._create_badge("By Hand", "Manual Assignment", condition, grant_only_once=once)
			self.assertEqual(assign_badge(badge.name), "success")
			self.assertEqual(self._assignments(badge), awards)

	def test_a_badge_needs_a_record_type_its_author_can_read(self):
		moderator = self._user("Badge Moderator", Role.MODERATOR)
		frappe.set_user(moderator)
		badge = frappe.get_doc(
			{
				"doctype": "LMS Badge",
				"title": f"Token {self.hash}",
				"event": "Manual Assignment",
				"reference_doctype": "OAuth Bearer Token",
				"user_field": "user",
				"condition": "{}",
				"image": "/assets/lms/images/badge.png",
				"description": "Reads tokens",
			}
		)
		with self.assertRaisesRegex(frappe.PermissionError, "cannot read"):
			badge.insert()

	def test_failing_badge_condition_does_not_fail_the_save(self):
		badge = self._create_badge("Broken", "New", "doc.description.missing_attribute.upper()")

		# Asserted on the call, not the row: Error Log is not a database table on every
		# frappe version.
		with patch("frappe.log_error", wraps=frappe.log_error) as log_error:
			todo = self._save_todo_as_student(description="broken badge")

		self.assertTrue(frappe.db.exists("ToDo", todo.name))
		self.assertEqual(self._assignments(badge), 0)
		log_error.assert_called_once()
		logged = log_error.call_args.kwargs
		self.assertIn(badge.name, logged["title"])
		self.assertEqual((logged["reference_doctype"], logged["reference_name"]), ("ToDo", todo.name))

	def test_value_change_badge_awards_once_on_the_transition(self):
		badge = self._create_badge("Closer", "Value Change", "doc.status == 'Closed'")
		todo = self._save_todo_as_student(description="open task")
		todo.save()
		self.assertEqual(self._assignments(badge), 0)

		todo.status = "Closed"
		todo.save()
		self.assertEqual(self._assignments(badge), 1)

		todo.description = "still closed"
		todo.save()
		todo.db_set("description", "closed again")
		self.assertEqual(self._assignments(badge), 1)


class TestUsernameCopies(BaseTestUtils):
	def test_a_new_username_reaches_the_rows_that_copy_it(self):
		"""Profiles are opened by username, so a stale copy links to a page that is not there."""
		course = self._course_with_lessons(self._user("Author", Role.INSTRUCTOR)).name
		learner = self._user("Learner")
		enrollment = self._create_enrollment(learner, course).name
		user = frappe.get_doc("User", learner)
		user.username = f"renamed-{frappe.generate_hash(length=6)}"
		user.save()
		self.assertEqual(frappe.db.get_value("LMS Enrollment", enrollment, "member_username"), user.username)


class TestCopiedNames(BaseTestUtils):
	def _rename(self, user: str, first_name: str) -> frappe.Document:
		doc = frappe.get_doc("User", user)
		doc.first_name = first_name
		doc.save()
		return doc

	def test_a_new_name_reaches_the_records_that_copy_it(self):
		"""Certificates and lists print the copy, so a stale one shows the old name."""
		course = self._course_with_lessons(self._user("Author", Role.INSTRUCTOR)).name
		learner = self._user("Learner")
		enrollment = self._create_enrollment(learner, course).name
		certificate = self._create_certificate(course, learner).name

		renamed = self._rename(learner, "Renamed")

		for doctype, name in (("LMS Certificate", certificate), ("LMS Enrollment", enrollment)):
			self.assertEqual(frappe.db.get_value(doctype, name, "member_name"), renamed.full_name)

	def test_a_new_name_reaches_the_evaluator_name_and_stays_after_a_save(self):
		course = self._course_with_lessons(self._user("Author", Role.INSTRUCTOR)).name
		learner = self._user("Learner")
		evaluator = self._user("Grader", Role.EVALUATOR)
		self._create_enrollment(learner, course)
		certificate = self._create_certificate(course, learner)
		certificate.evaluator = evaluator
		certificate.save()

		renamed = self._rename(evaluator, "Renamed")

		certificate.reload()
		self.assertEqual(certificate.evaluator_name, renamed.full_name)
		certificate.save()
		self.assertEqual(certificate.evaluator_name, renamed.full_name)
		self.assertNotEqual(certificate.member_name, renamed.full_name)


class TestStreak(BaseTestUtils):
	def test_a_weekend_does_not_break_a_streak(self):
		friday, saturday, monday = getdate("2026-12-11"), getdate("2026-12-12"), getdate("2026-12-14")
		for today, active in (
			(monday, [friday]),
			(saturday, [friday, saturday]),
			(monday, [friday, saturday]),
		):
			with self.subTest(today=today), patch("lms.lms.profile.getdate", return_value=today):
				self.assertEqual(calculate_current_streak(active, 3), 3)
		with patch("lms.lms.profile.getdate", return_value=getdate("2026-12-15")):
			self.assertEqual(calculate_current_streak([friday], 3), 0)


class TestSearchUsersByRole(BaseTestUtils):
	def test_lists_each_holder_of_the_roles_once(self):
		hash = frappe.generate_hash(length=6)
		both = self._create_user(
			f"sr-both-{hash}@example.com", f"Both{hash}", None, [Role.INSTRUCTOR, Role.EVALUATOR]
		)
		learner = self._create_user(f"sr-learner-{hash}@example.com", f"Learner{hash}", None, [Role.STUDENT])
		frappe.set_user(both.name)
		try:
			found = search_users_by_role(hash, [Role.INSTRUCTOR, Role.EVALUATOR])
		finally:
			frappe.set_user("Administrator")
		self.assertEqual([row["value"] for row in found], [both.username])
		self.assertNotIn(learner.username, [row["value"] for row in found])


class TestPeopleDetails(BaseTestUtils):
	def test_details_cover_only_the_people_of_a_course(self):
		editor = self._user("Detail Editor", Role.INSTRUCTOR)
		stranger = self._user("Detail Stranger", Role.INSTRUCTOR)
		staff = self._user("Detail Staff", Role.INSTRUCTOR)
		course = self._create_course(f"Details {frappe.generate_hash(length=6)}", instructor=staff)
		course.append("people", {"member": editor, "role": "Editor"})
		course.save()
		frappe.set_user(staff)
		try:
			found = get_people_details([editor, stranger, "nobody@example.com"], "LMS Course")
		finally:
			frappe.set_user("Administrator")
		self.assertEqual([row.name for row in found], [editor])


class TestPeopleSearchEmails(BaseTestUtils):
	"""E-1: a user ID or email reaches Moderators only; other staff pick people by username."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=8)
		cls.target = cls._user(f"Zed{cls.hash}", Role.INSTRUCTOR, Role.EVALUATOR)
		cls.email = frappe.db.get_value("User", cls.target, "email")
		cls.learner = cls._user("Learner")
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR, Role.EVALUATOR)
		cls.moderator = cls._user("Moderator", Role.MODERATOR)

	def searches(self, txt):
		link = ("User", txt, "name", 0, 20)
		return {
			"search_users": lambda: search_users(*link),
			"search_user_ids": lambda: search_user_ids(*link),
			"user_query": lambda: user_query(*link),
			"search_people": lambda: search_people("LMS Course", txt=txt),
			"search_people by ID": lambda: search_people("LMS Course", names=[self.target]),
			"search_users_by_role": lambda: search_users_by_role(txt, [Role.INSTRUCTOR]),
			"get_people_details": lambda: get_people_details([self.target], "LMS Course"),
			"get_names_for_mentions": lambda: get_names_for_mentions(txt),
			"get_members": lambda: get_members(search=txt),
			"get_member": lambda: get_member(self.target),
		}

	def payloads(self, user, txt):
		frappe.set_user(user)
		for name, search in self.searches(txt).items():
			try:
				yield name, frappe.as_json(search())
			except frappe.PermissionError:
				yield name, ""

	def test_a_learner_or_instructor_gets_no_email_from_a_people_search(self):
		for user in (self.learner, self.instructor):
			for txt in (self.hash, self.email):
				for name, payload in self.payloads(user, txt):
					with self.subTest(user=user, txt=txt, search=name):
						self.assertNotIn(self.email, payload)
		found = dict(self.payloads(self.instructor, self.hash))
		self.assertIn(f"Zed{self.hash}", found["search_people"])
		self.assertEqual(dict(self.payloads(self.learner, self.hash))["search_users"], "[]")

	def test_a_search_shows_only_the_users_the_site_lets_the_caller_see(self):
		add_user_permission("User", self.instructor, self.instructor)
		found = dict(self.payloads(self.instructor, self.hash))
		found["search_evaluators"] = frappe.as_json(
			search_evaluators("Evaluator Schedule", self.hash, "name", 0, 20)
		)
		for name in (
			"search_users",
			"search_user_ids",
			"user_query",
			"search_people",
			"search_people by ID",
			"search_users_by_role",
			"search_evaluators",
		):
			with self.subTest(search=name):
				self.assertEqual(found[name], "[]")

	def test_a_moderator_gets_the_email_where_the_members_list_and_people_picker_show_it(self):
		found = dict(self.payloads(self.moderator, self.hash))
		for name in ("search_people", "get_members", "get_member"):
			with self.subTest(search=name):
				self.assertIn(self.email, found[name])
