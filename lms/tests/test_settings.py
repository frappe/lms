import json
import re
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils.password import has_password, update_password

from lms.lms.doctype.lms_settings.lms_settings import (
	GATE_FIELDS,
	get_public_settings,
	set_system_preferences,
)
from lms.lms.embeds import (
	BUILTIN_EMBED_SERVICES,
	get_embed_settings,
	pattern_matches,
	save_embed_settings,
	validate_url_pattern,
)
from lms.lms.onboarding import (
	save_brand,
	save_setup,
	set_first_password,
)
from lms.lms.services.conferencing import REQUEST_TIMEOUT_SECONDS, ZoomService
from lms.lms.sidebar import (
	save_sidebar_items,
)
from lms.lms.users.session import get_user_info
from lms.tests.test_helpers import BaseTestUtils
from lms.unsplash import get_photos


class TestPassingNeedsCompletion(IntegrationTestCase):
	def test_turning_completion_off_turns_its_passing_off(self):
		settings = frappe.get_single("LMS Settings")
		settings.update(
			{
				"enforce_quiz_completion": 0,
				"enforce_quiz_passing": 1,
				"enforce_open_ended_quiz_passing": 1,
				"enforce_assignment_completion": 1,
				"enforce_assignment_passing": 1,
			}
		)
		settings.validate_passing_needs_completion()
		self.assertEqual(settings.enforce_quiz_passing, 0)
		self.assertEqual(settings.enforce_open_ended_quiz_passing, 0)
		self.assertEqual(settings.enforce_assignment_passing, 1)


class TestDataImportPermission(IntegrationTestCase):
	def test_a_system_manager_imports_what_a_moderator_does(self):
		roles = {row.role for row in frappe.get_meta("LMS Course").permissions if row.get("import")}
		self.assertLessEqual({"Moderator", "System Manager"}, roles)


class TestPublicSettings(IntegrationTestCase):
	def set(self, **values):
		for field, value in values.items():
			frappe.db.set_single_value("LMS Settings", field, value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")
		self.addCleanup(frappe.clear_document_cache, "LMS Settings", "LMS Settings")

	def test_the_contact_address_never_leaves_the_server(self):
		"""E-10"""
		self.set(contact_us_email="help@example.com", allow_guest_access=1)
		settings = get_public_settings()
		self.assertNotIn("contact_us_email", settings)
		self.assertTrue(settings["has_contact_email"])

	def test_a_guest_gets_only_the_gate_when_guest_access_is_off(self):
		self.set(allow_guest_access=0, livecode_url="https://code.example.com")
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertEqual(set(get_public_settings()), set(GATE_FIELDS))


class TestSidebar(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.settings = frappe.get_single("LMS Settings")
		self.settings.reload()

	def test_save_sidebar_items_requires_moderator(self):
		student = self._create_user(
			"sidebar.student@example.com", "Sidebar", "Student", roles=["LMS Student"]
		)

		frappe.set_user(student.name)
		try:
			self.assertRaises(frappe.PermissionError, save_sidebar_items, rows=[])
		finally:
			frappe.set_user("Administrator")

	def test_save_sidebar_items_rejects_deleting_hiding_or_escaping_the_site(self):
		def deleted_standard_row():
			return []

		def hiding_home():
			rows = [
				{field: row.get(field) for field in ("name1", "is_standard", "item_type", "hidden")}
				for row in self.settings.sidebar_items
			]
			for row in rows:
				if row["name1"] == "home":
					row["hidden"] = 1
			return rows

		def off_site_route():
			return [
				{
					"name1": "custom_route",
					"item_type": "Route",
					"route": "//evil.example.com",
					"title": "Escape",
					"icon": "lucide-link",
				}
			]

		cases = [
			("deleted_standard_row", deleted_standard_row),
			("hiding_home", hiding_home),
			("off_site_route", off_site_route),
		]
		for case, build_rows in cases:
			with self.subTest(case=case):
				self.assertRaises(frappe.ValidationError, save_sidebar_items, rows=build_rows())


PATTERN_CASES = json.loads((Path(__file__).parent / "fixtures" / "embed_pattern_cases.json").read_text())


FRONTEND_PROVIDERS = Path(__file__).parents[2] / "frontend" / "src" / "utils" / "embeds" / "providers.ts"


class TestEmbeds(unittest.TestCase):
	def test_pattern_cases_from_fixture(self):
		for case in PATTERN_CASES["cases"]:
			with self.subTest(case=case):
				self.assertEqual(pattern_matches(case["pattern"], case["url"]), case["matches"])

	def test_own_site_pattern_throws(self):
		with self.assertRaises(frappe.ValidationError):
			validate_url_pattern(f"https://{frappe.local.site}/*")

	def test_builtin_keys_match_frontend_registry(self):
		keys = re.findall(r"key: '([A-Za-z]+)'", FRONTEND_PROVIDERS.read_text())
		self.assertEqual(keys, list(BUILTIN_EMBED_SERVICES))


class TestEmbedSettings(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.settings = frappe.get_single("LMS Settings")
		self.settings.set("trusted_embeds", [])
		self.settings.set("disabled_embed_services", [])

	def test_embed_settings_requires_role(self):
		student = self._create_user("embed.student@example.com", "Embed", "Student", ["LMS Student"])
		frappe.set_user(student.name)
		with self.assertRaises(frappe.PermissionError):
			get_embed_settings()
		with self.assertRaises(frappe.PermissionError):
			save_embed_settings([], [])


class TestLivecodeUrl(BaseTestUtils):
	def save_as(self, user: str, url: str) -> None:
		frappe.set_user(user)
		settings = frappe.get_doc("LMS Settings")
		settings.livecode_url = url
		settings.save()

	def test_only_a_system_manager_changes_the_script_source(self):
		before = frappe.db.get_single_value("LMS Settings", "livecode_url")
		moderator = self._user("Livecode Mod", "Moderator")
		with self.assertRaises(frappe.PermissionError):
			self.save_as(moderator, "https://evil.example.com")
		# A save that leaves the address alone is still a Moderator's.
		self.save_as(moderator, before)

		frappe.set_user("Administrator")
		with self.assertRaises(frappe.ValidationError):
			self.save_as("Administrator", "javascript:alert(1)")
		self.save_as("Administrator", "https://code.example.com")
		self.assertEqual(
			frappe.db.get_single_value("LMS Settings", "livecode_url"), "https://code.example.com"
		)


class TestSystemPreferences(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.language = frappe.db.get_single_value("System Settings", "language")
		self.time_zone = frappe.db.get_single_value("System Settings", "time_zone")

	def tearDown(self):
		frappe.db.set_single_value("System Settings", "language", self.language)
		frappe.db.set_single_value("System Settings", "time_zone", self.time_zone)
		super().tearDown()

	def test_set_system_preferences_requires_system_manager(self):
		student = self._create_user("prefs.student@example.com", "Prefs", "Student", roles=["LMS Student"])

		frappe.set_user(student.name)
		try:
			self.assertRaises(frappe.PermissionError, set_system_preferences, language="de")
		finally:
			frappe.set_user("Administrator")


class TestOnboarding(BaseTestUtils):
	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_setup_is_only_for_system_managers(self):
		moderator = self._create_user(
			"onboarding.moderator@example.com", "Onboarding", "Moderator", roles=["Moderator"]
		)
		frappe.set_user(moderator.name)
		self.assertRaises(frappe.PermissionError, save_setup, "Publish my first course")

	def test_only_an_uploaded_logo_is_kept(self):
		owner = self._create_user("brand.owner2@example.com", "Brand", "Owner", roles=["System Manager"])
		frappe.set_user(owner.name)
		self.assertRaises(
			frappe.ValidationError, save_brand, "Acme Academy", "https://elsewhere.example.com/logo.png"
		)


class TestFirstPassword(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.owner = self._create_user(
			"cloud.owner@example.com", "Cloud", "Owner", roles=["System Manager"], user_type="System User"
		)
		frappe.db.delete("__Auth", {"doctype": "User", "name": self.owner.name})

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_user_with_a_password_cannot_use_it(self):
		update_password(self.owner.name, "Eastern_43A1W")
		frappe.set_user(self.owner.name)
		self.assertRaises(frappe.PermissionError, set_first_password, "Another_43A1W")

	def test_only_the_site_owner_sets_a_first_password(self):
		for roles in (["LMS Student"], ["Moderator", "LMS Instructor"]):
			user = self._create_user(f"no.password.{len(roles)}@example.com", "No", "Password", roles=roles)
			frappe.db.delete("__Auth", {"doctype": "User", "name": user.name})
			frappe.set_user(user.name)
			self.assertRaises(frappe.PermissionError, set_first_password, "Another_43A1W")
			frappe.set_user("Administrator")

	def test_the_site_owner_sets_a_first_password(self):
		frappe.set_user(self.owner.name)
		set_first_password("Eastern_43A1W")
		frappe.set_user("Administrator")
		self.assertTrue(has_password(self.owner.name))


class TestUnsplashPhotos(BaseTestUtils):
	"""Unsplash needs an access key that most sites never set; the picker then gets an empty list."""

	def setUp(self):
		super().setUp()
		self.original_key = frappe.db.get_single_value("LMS Settings", "unsplash_access_key")
		frappe.db.set_single_value("LMS Settings", "unsplash_access_key", "")
		self.clear_cache()

	def tearDown(self):
		frappe.db.set_single_value("LMS Settings", "unsplash_access_key", self.original_key)
		self.clear_cache()
		super().tearDown()

	def clear_cache(self):
		for keyword in ("", "mountain"):
			frappe.cache.delete_value(f"unsplash_photos:{keyword}")

	def test_the_key_is_stored_encrypted(self):
		settings = frappe.get_single("LMS Settings")
		settings.unsplash_access_key = "secret-key"
		settings.save()
		self.assertNotEqual(frappe.db.get_single_value("LMS Settings", "unsplash_access_key"), "secret-key")
		with patch("requests.get") as get:
			get.return_value.json.return_value = []
			get_photos()
		self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Client-ID secret-key")


SERVICE_REQUESTS = "lms.lms.services.conferencing.requests"


class TestZoomRequestTimeouts(UnitTestCase):
	def zoom(self) -> ZoomService:
		"""A service on an in-memory account, so no Zoom Settings row is needed."""
		service = ZoomService.__new__(ZoomService)
		service.account = "any-account"
		service.settings = frappe._dict(
			enabled=1, account_id="acct", client_id="cid", get_password=lambda **kwargs: "secret"
		)
		service.headers = {}
		return service

	def test_every_zoom_call_passes_the_shared_timeout(self):
		response = MagicMock(
			status_code=200, ok=True, **{"json.return_value": {"access_token": "tok", "participants": []}}
		)
		live_class = frappe._dict(
			title="Class", date="2026-08-04", time="10:00:00", duration=30, meeting_id="1"
		)
		calls = {
			"token": ("post", lambda zoom: zoom.get_access_token()),
			"meeting": ("post", lambda zoom: zoom.create_meeting(live_class)),
			"delete": ("delete", lambda zoom: zoom.delete_meeting(live_class)),
			"attendance": ("get", lambda zoom: zoom.get_participants("abc/==")),
		}
		for name, (verb, call) in calls.items():
			with (
				self.subTest(call=name),
				patch(f"{SERVICE_REQUESTS}.{verb}", return_value=response) as request,
			):
				try:
					call(self.zoom())
				except frappe.ValidationError:
					pass  # create_meeting wants a 201; the request was still made
				self.assertEqual(request.call_args.kwargs["timeout"], REQUEST_TIMEOUT_SECONDS)


QUERY = "lms.lms.payments.gateways.search_currencies"


def search_currencies(*args):
	return frappe.call(QUERY, *args)


PILOT_CONF = {"pilot_endpoint": "https://pilot.example.test", "pilot_auth_token": "token"}


class TestSessionGrants(BaseTestUtils):
	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_each_role_gets_only_its_own_grants(self):
		grants = (
			"can_create_course",
			"can_review_assessments",
			"can_grade_assignments",
			"can_publish",
			"can_manage_settings",
			"can_set_availability",
			"can_list_all_batches",
			"can_author_assessments",
		)
		cases = (
			("LMS Student", (False, False, False, False, False, False, False, False)),
			("LMS Instructor", (True, True, False, False, False, False, True, True)),
			("LMS Evaluator", (False, True, True, False, False, True, True, True)),
			("Moderator", (True, True, True, True, False, False, True, True)),
			("System Manager", (True, True, True, True, True, False, True, True)),
		)
		for role, expected in cases:
			user = self._create_user(
				f"grant-{frappe.generate_hash(length=6)}@example.com", "Grant", role.split()[-1], [role]
			)
			frappe.set_user(user.name)
			with self.subTest(role=role):
				info = get_user_info()
				self.assertEqual(tuple(bool(info[grant]) for grant in grants), expected)


class TestCloudSettingsContext(BaseTestUtils):
	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_disabled_for_non_system_manager_on_pilot_site(self):
		student = self._create_user(
			f"cloud-{frappe.generate_hash(length=6)}@example.com", "Cloud", "Student", ["LMS Student"]
		)
		frappe.set_user(student.name)
		with patch.dict(frappe.local.conf, PILOT_CONF):
			self.assertEqual(get_user_info()["cloud_settings"], {"enabled": False})
