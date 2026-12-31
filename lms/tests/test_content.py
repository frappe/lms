import json
import re
import time
import unittest
from pathlib import Path

import frappe
from frappe.utils import flt

import lms
from lms.lms.catalog.batches import get_batch_count, get_batches
from lms.lms.catalog.courses import get_courses
from lms.lms.doctype.lms_course_review.lms_course_review import save_review
from lms.lms.html_sanitizer import FORM_CONTROL_TAGS
from lms.lms.lessons.content import SANITISER_ARTEFACTS, sanitize_editorjs, undo_sanitiser_artefacts
from lms.lms.list_filters import MAX_PAGE_LENGTH
from lms.lms.schedule_utils import get_evaluation_display_timezone
from lms.tests.test_helpers import BaseTestUtils


class TestCatalogPaging(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		instructor = cls._user("Paging Instructor", "LMS Instructor")
		cls.category = (
			frappe.get_doc({"doctype": "LMS Category", "category": "Paging Category"}).insert().name
		)
		cls.featured = set()
		for featured in (1, 1, 0, 0):
			course = cls._course_with_lessons(instructor, category=cls.category, featured=featured).name
			cls.featured.add(course) if featured else None
		cls.courses = set(frappe.get_all("LMS Course", {"category": cls.category}, pluck="name"))

	def test_featured_courses_lead_and_every_course_appears_once_across_pages(self):
		filters = {"published": 1, "live": 1, "category": self.category}
		first = [row.name for row in get_courses(filters=dict(filters), start=0, limit_page_length=3)]
		second = [row.name for row in get_courses(filters=dict(filters), start=3, limit_page_length=3)]
		self.assertEqual(set(first[:2]), self.featured)
		self.assertEqual(sorted(first + second), sorted(self.courses))

	def test_the_batch_count_agrees_with_the_batch_list(self):
		listed = get_batches(filters={"published": 1}, start=0, limit_page_length=MAX_PAGE_LENGTH)
		self.assertEqual(get_batch_count(filters={"published": 1}), len(listed))


class TestEvaluationDisplayTimezone(BaseTestUtils):
	def test_the_batch_timezone_wins_over_the_courses(self):
		instructor = self._user("Timezone Instructor", "LMS Instructor")
		course = self._course_with_lessons(instructor, timezone="Asia/Tokyo").name
		batch = self._create_batch(course, instructor, "Timezone Batch", evaluator=None).name
		frappe.db.set_value("LMS Batch", batch, "timezone", "Europe/Berlin")
		self.assertEqual(get_evaluation_display_timezone(course, batch), "Europe/Berlin")


class TestEditorJsSanitisation(unittest.TestCase):
	def test_a_key_with_markup_cannot_replace_a_real_one(self):
		real = [{"type": "paragraph", "data": {"text": "real"}}]
		raw = json.dumps({"blocks": real, "blocks<script></script>": [{"type": "paragraph"}]})
		self.assertEqual(json.loads(sanitize_editorjs(raw))["blocks"], real)

	def test_content_that_nests_too_deeply_hides_no_markup(self):
		deep = "[" * 40 + r'"\u003cimg src=x onerror=alert(1)\u003E"' + "]" * 40
		stored = sanitize_editorjs(deep)
		self.assertIn("&lt;img", stored)
		self.assertNotIn("u003c", stored.lower())

	def test_form_controls_leave_only_their_text(self):
		text = '<b>Log in</b><form action="https://example.com"><input name="pwd"><button>Go</button></form>'
		raw = json.dumps({"blocks": [{"type": "paragraph", "data": {"text": text}}]})
		stored = json.loads(sanitize_editorjs(raw))["blocks"][0]["data"]["text"]
		self.assertEqual(stored, "<b>Log in</b>Go")

	def test_a_repair_reads_the_text_once(self):
		opening = r'="\&quot;'
		self.assertEqual(
			undo_sanitiser_artefacts(rf'<a href{opening}x\&quot;" rel="noopener noreferrer">{opening}'),
			rf"<a href=\"x\" rel=\"noopener noreferrer\">{opening}",
		)
		started = time.monotonic()
		for text in (opening * 40_000, r'\&quot;"' + opening * 40_000):
			self.assertEqual(undo_sanitiser_artefacts(text), text)
		self.assertLess(time.monotonic() - started, 2)

	def test_repair_rules_match_the_frontend(self):
		source = (Path(lms.__file__).parent.parent / "frontend/src/utils/lessonForm.ts").read_text()
		block = source[source.index("const SANITISER_ARTEFACTS") :].split("\n]\n", 1)[0]
		frontend = [
			# JS string literal to its value, then `$1` to Python's `\1`.
			(pattern, replacement.replace("\\\\", "\\").replace("$1", "\\1"))
			for pattern, replacement in re.findall(r"\[/(.+?)/g, '(.+?)'\]", block)
		]
		backend = [
			(pattern.pattern, replacement.replace("\\\\", "\\"))
			for pattern, replacement in SANITISER_ARTEFACTS
		]
		self.assertTrue(frontend, "could not read SANITISER_ARTEFACTS from lessonForm.ts")
		self.assertEqual(frontend, backend)


class TestEditorJsEmbedSources(unittest.TestCase):
	"""An embed block's `data.embed` becomes an iframe `src`, so only external http(s) URLs are kept."""

	def _kept(self, embed, service="drive"):
		block = {"type": "embed", "data": {"service": service, "source": "x", "embed": embed}}
		raw = json.dumps({"blocks": [{"type": "paragraph", "data": {"text": "a"}}, block]})
		return [b["type"] for b in json.loads(sanitize_editorjs(raw))["blocks"]] == ["paragraph", "embed"]

	def test_drops_non_http_schemes(self):
		for embed in (
			"javascript:alert(document.domain)//x",
			"JaVaScRiPt:alert(1)",
			" javascript:alert(1)",
			"java\tscript:alert(1)",
			"javascript&colon;alert(1)",
			"data:text/html,%3Cscript%3Ealert(1)%3C/script%3E",
			"vbscript:msgbox(1)",
			"https&#58;//evil.example",
			"https:\t//evil.example",
			"/files/page.html",
			"//evil.example/x",
			"https://[broken",
			"",
			None,
		):
			with self.subTest(embed=embed):
				self.assertFalse(self._kept(embed))

	def test_drops_a_frame_of_the_site_itself(self):
		site = frappe.local.site
		for embed in (
			f"https://{site}/files/page.html",
			f"http://{site.upper()}:8000/x",
			f"https://u@{site}/x",
		):
			with self.subTest(embed=embed):
				self.assertFalse(self._kept(embed))


SAFE_HTML_LEVELS = (
	Path(__file__).parent.parent.parent / "frontend" / "src" / "directives" / "safeHtmlLevels.ts"
)


RICH_FORBID_TAGS = re.compile(r"rich:\s*\{.*?FORBID_TAGS:\s*\[(.*?)\]", re.DOTALL)


class TestFormControlTagParity(unittest.TestCase):
	def test_the_rich_profile_forbids_exactly_what_the_backend_strips(self):
		self.assertTrue(SAFE_HTML_LEVELS.exists(), f"{SAFE_HTML_LEVELS} moved; repoint this guard")

		match = RICH_FORBID_TAGS.search(SAFE_HTML_LEVELS.read_text())
		# Distinct from a parity failure on purpose: a restructured file is a broken
		# guard to repair, not a security regression to chase.
		self.assertIsNotNone(match, "could not find the rich profile's FORBID_TAGS; repair this guard")

		frontend = set(re.findall(r"'([^']+)'", match.group(1)))
		self.assertEqual(
			frontend,
			{*FORM_CONTROL_TAGS, "style"},  # Frappe itself drops <style> with its CSS
			"safeHtmlLevels.ts and html_sanitizer.FORM_CONTROL_TAGS have diverged. The SPA "
			"hides what it forbids; only the backend list keeps it out of email and exports.",
		)


class TestCourseReviews(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.learner = cls._user("Reviewer")
		cls.course = cls._course_with_lessons(cls._user("Review Instructor", "LMS Instructor")).name
		cls._create_enrollment(cls.learner, cls.course)

	def review(self, text="Fine", rating=1):
		frappe.set_user(self.learner)
		try:
			return frappe.get_doc("LMS Course Review", save_review(self.course, rating, text))
		finally:
			frappe.set_user("Administrator")

	def test_only_an_enrolled_learner_reviews_once_and_the_course_rating_follows(self):
		frappe.set_user(self._user("Not Enrolled"))
		with self.assertRaisesRegex(frappe.ValidationError, "enrolled"):
			save_review(self.course, 1, "Drive-by")
		review = self.review()
		self.assertEqual(flt(frappe.db.get_value("LMS Course", self.course, "rating")), 5)
		self.assertEqual(self.review("Changed my mind", 0.6).name, review.name)
		self.assertEqual(frappe.db.count("LMS Course Review", {"course": self.course}), 1)
		review.reload()
		review.delete()
		self.assertEqual(flt(frappe.db.get_value("LMS Course", self.course, "rating")), 0)

	def test_a_review_keeps_no_tags(self):
		for text in (
			"Great course <img src=x onerror=alert(1)",
			"Sign in <form action=x><input type=password><button>Go</button></form>",
			"&lt;b&gt;bold&lt;/b&gt;",
			"hi &amp;amp;amp;amp;lt;form action=x&amp;amp;amp;amp;gt;",
		):
			frappe.db.delete("LMS Course Review", {"course": self.course})
			with self.subTest(text=text):
				stored = self.review(text).review
				for tag in ("<img", "<form", "<b>"):
					self.assertNotIn(tag, stored)
