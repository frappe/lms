import json
import re
import unittest
import unittest.mock
from pathlib import Path

import frappe

from lms.lms.doctype.lms_settings.lms_settings import get_public_settings
from lms.lms.embeds import (
	BUILTIN_EMBED_PREFIXES,
	BUILTIN_EMBED_SERVICES,
	get_embed_settings,
	has_builtin_embed_url,
	is_embed_enabled,
	pattern_matches,
	save_embed_settings,
	validate_url_pattern,
)
from lms.lms.test_helpers import BaseTestUtils

PATTERN_CASES = json.loads((Path(__file__).parent / "fixtures" / "embed_pattern_cases.json").read_text())
FRONTEND_PROVIDERS = Path(__file__).parents[2] / "frontend" / "src" / "utils" / "embeds" / "providers.ts"


class TestEmbeds(unittest.TestCase):
	def test_pattern_cases_from_fixture(self):
		for case in PATTERN_CASES["cases"]:
			with self.subTest(case=case):
				self.assertEqual(pattern_matches(case["pattern"], case["url"]), case["matches"])

	def test_invalid_patterns_throw(self):
		for pattern in PATTERN_CASES["invalid_patterns"]:
			with self.subTest(pattern=pattern), self.assertRaises(frappe.ValidationError):
				validate_url_pattern(pattern)

	def test_valid_patterns_pass(self):
		for case in PATTERN_CASES["cases"]:
			with self.subTest(pattern=case["pattern"]):
				validate_url_pattern(case["pattern"])

	def test_own_site_pattern_throws(self):
		with self.assertRaises(frappe.ValidationError):
			validate_url_pattern(f"https://{frappe.local.site}/*")

	def test_wildcard_over_own_site_throws(self):
		with unittest.mock.patch("lms.lms.embeds.get_url", return_value="https://lms.example.com"):
			with self.assertRaises(frappe.ValidationError):
				validate_url_pattern("https://*.example.com/*")

	def test_builtin_keys_match_frontend_registry(self):
		keys = re.findall(r"key: '([A-Za-z]+)'", FRONTEND_PROVIDERS.read_text())
		self.assertEqual(keys, list(BUILTIN_EMBED_SERVICES))

	def test_is_embed_enabled(self):
		config = {"disabled_services": ["vimeo"], "trusted_patterns": ["https://view.genial.ly/*"]}
		self.assertTrue(is_embed_enabled({"service": "youtube", "embed": "abc"}, config))
		self.assertFalse(
			is_embed_enabled({"service": "vimeo", "embed": "https://player.vimeo.com/video/1"}, config)
		)
		self.assertTrue(
			is_embed_enabled({"service": "trusted", "embed": "https://view.genial.ly/abc"}, config)
		)
		self.assertFalse(is_embed_enabled({"service": "trusted", "embed": "https://evil.com/x"}, config))
		self.assertFalse(is_embed_enabled({"service": "mystery"}, config))

	def test_builtin_embed_url_accepts_stored_forms(self):
		for service, embed in (
			("youtube", "QhA4h6qD4wY"),
			("youtube", "https://www.youtube.com/embed/QhA4h6qD4wY"),
			("vimeo", "https://player.vimeo.com/video/1?h=abc"),
			("codepen", "https://codepen.io/u/embed/abc?height=300"),
			("github", 'data:text/html;charset=utf-8,<script src="https://gist.github.com/u/a.js"></script>'),
		):
			with self.subTest(service=service, embed=embed):
				self.assertTrue(has_builtin_embed_url(service, embed))

	def test_builtin_embed_url_rejects_foreign_hosts(self):
		for service, embed in (
			("codepen", "https://evil.example"),
			("codepen", "https://codepen.io.evil.example/x"),
			("codepen", "https://codepen.io@evil.example/x"),
			("codepen", "https://codepen.io:8443/x"),
			("drive", "https://docs.google.com/document/d/1/preview"),
			("youtube", "https://evil.example/embed/x"),
			("youtube", None),
		):
			with self.subTest(service=service, embed=embed):
				self.assertFalse(has_builtin_embed_url(service, embed))
				self.assertFalse(is_embed_enabled({"service": service, "embed": embed}, self.open_config()))

	def open_config(self):
		return {"disabled_services": [], "trusted_patterns": []}

	def test_builtin_prefixes_match_frontend_registry(self):
		source = FRONTEND_PROVIDERS.read_text()
		block = source.split("BUILTIN_EMBED_PREFIXES: Record<string, string[]> = {", 1)[1].split("\n}", 1)[0]
		frontend = {
			key: tuple(re.findall(r"'([^']*)'", values))
			for key, values in re.findall(r"(\w+): \[([^\]]*)\]", block)
		}
		self.assertEqual(frontend, BUILTIN_EMBED_PREFIXES)


class TestEmbedSettings(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.settings = frappe.get_single("LMS Settings")
		self.settings.set("trusted_embeds", [])
		self.settings.set("disabled_embed_services", [])

	def add_trusted(self, pattern, enabled=1):
		self.settings.append("trusted_embeds", {"title": pattern, "url_pattern": pattern, "enabled": enabled})

	def test_settings_rejects_invalid_pattern(self):
		self.add_trusted("http://x.com/*")
		with self.assertRaises(frappe.ValidationError):
			self.settings.save()

	def test_settings_rejects_duplicate_pattern(self):
		self.add_trusted("https://x.com/*")
		self.add_trusted("https://x.com/*")
		with self.assertRaises(frappe.ValidationError):
			self.settings.save()

	def test_settings_rejects_duplicate_after_strip_and_host_case(self):
		self.add_trusted("https://x.com/*")
		self.add_trusted(" https://X.COM/* ")
		with self.assertRaises(frappe.ValidationError):
			self.settings.save()

	def test_settings_strips_trusted_rows(self):
		self.settings.append(
			"trusted_embeds",
			{"title": " Genially ", "url_pattern": " https://view.genial.ly/* ", "enabled": 1},
		)
		self.settings.save()
		row = frappe.get_single("LMS Settings").trusted_embeds[0]
		self.assertEqual((row.title, row.url_pattern), ("Genially", "https://view.genial.ly/*"))

	def test_settings_rejects_unknown_disabled_service(self):
		self.settings.append("disabled_embed_services", {"service": "mystery"})
		with self.assertRaises(frappe.ValidationError):
			self.settings.save()

	def test_get_public_settings_exposes_enabled_patterns_only(self):
		self.add_trusted("https://view.genial.ly/*")
		self.add_trusted("https://off.example.com/*", enabled=0)
		self.settings.append("disabled_embed_services", {"service": "vimeo"})
		self.settings.save()
		self.assertEqual(
			get_public_settings()["embeds"],
			{"disabled_services": ["vimeo"], "trusted_patterns": ["https://view.genial.ly/*"]},
		)

	def embed_content(self, *embeds):
		blocks = [
			{"id": f"b{index}", "type": "embed", "data": {"service": service, "embed": url}}
			for index, (service, url) in enumerate(embeds)
		]
		return json.dumps({"time": 1, "blocks": blocks, "version": "2.29.0"})

	def create_lesson_with_embeds(self, title, chapter, course, *embeds):
		lesson = self._create_lesson(title, chapter.name, course.name)
		frappe.db.set_value("Course Lesson", lesson.name, "content", self.embed_content(*embeds))

	def get_usage(self):
		settings = get_embed_settings()
		builtin = {row["key"]: row["lessons"] for row in settings["builtin"]}
		trusted = {row["url_pattern"]: row["lessons"] for row in settings["trusted"]}
		return builtin, trusted

	def test_embed_settings_counts_lessons(self):
		self._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor"])
		course = self._create_course()
		chapter = self._create_chapter("Embed Chapter", course.name)
		self.add_trusted("https://view.genial.ly/*")
		self.settings.save()
		before_builtin, before_trusted = self.get_usage()
		youtube = ("youtube", "https://www.youtube.com/embed/abc")
		genially = ("trusted", "https://view.genial.ly/x")
		self.create_lesson_with_embeds("Embed One", chapter, course, youtube, youtube)
		self.create_lesson_with_embeds("Embed Two", chapter, course, youtube, genially)
		builtin, trusted = self.get_usage()
		self.assertEqual(builtin["youtube"] - before_builtin["youtube"], 2)
		self.assertEqual(builtin["vimeo"], before_builtin["vimeo"])
		self.assertEqual(trusted["https://view.genial.ly/*"] - before_trusted["https://view.genial.ly/*"], 1)

	def test_embed_settings_requires_role(self):
		student = self._create_user("embed.student@example.com", "Embed", "Student", ["LMS Student"])
		frappe.set_user(student.name)
		with self.assertRaises(frappe.PermissionError):
			get_embed_settings()
		with self.assertRaises(frappe.PermissionError):
			save_embed_settings([], [])

	def test_moderator_can_read_and_save_embed_settings(self):
		moderator = self._create_user("embed.moderator@example.com", "Embed", "Moderator", ["Moderator"])
		frappe.set_user(moderator.name)
		self.assertTrue(get_embed_settings()["builtin"])
		rows = [{"title": "Genially", "url_pattern": "https://view.genial.ly/*", "enabled": 1}]
		result = save_embed_settings(["vimeo"], rows)
		self.assertEqual([row["url_pattern"] for row in result["trusted"]], ["https://view.genial.ly/*"])

	def test_save_embed_settings_reads_enabled_as_int(self):
		rows = [{"title": "Off", "url_pattern": "https://off.example.com/*", "enabled": "0"}]
		self.assertFalse(save_embed_settings([], rows)["trusted"][0]["enabled"])

	def test_save_embed_settings_round_trip(self):
		rows = [{"title": " Genially ", "url_pattern": " https://view.genial.ly/* ", "enabled": 1}]
		result = save_embed_settings(["vimeo"], rows)
		enabled = {row["key"]: row["enabled"] for row in result["builtin"]}
		self.assertFalse(enabled["vimeo"])
		self.assertTrue(enabled["youtube"])
		self.assertEqual(
			[(row["title"], row["url_pattern"], row["enabled"]) for row in result["trusted"]],
			[("Genially", "https://view.genial.ly/*", True)],
		)
		self.assertEqual(result, get_embed_settings())

	def test_save_embed_settings_rejects_bad_pattern(self):
		save_embed_settings(["vimeo"], [])
		with self.assertRaises(frappe.ValidationError):
			save_embed_settings([], [{"title": "Bad", "url_pattern": "http://x.com/*", "enabled": 1}])
		frappe.local.document_cache = {}
		self.assertEqual(
			[row.service for row in frappe.get_single("LMS Settings").disabled_embed_services], ["vimeo"]
		)
