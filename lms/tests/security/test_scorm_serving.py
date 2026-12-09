# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import os
import shutil
import tempfile
from unittest.mock import patch
from urllib.parse import unquote

import frappe
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.scorm import serve, storage
from lms.lms.scorm.serve import get_play_url, inject_bridge
from lms.lms.test_helpers import BaseTestUtils
from lms.page_renderers import SCORMRenderer
from lms.tests.scorm_helpers import ScormPackageMixin


class TestScormServing(ScormPackageMixin, BaseTestUtils):
	"""A package's files are served only behind a play token for a chapter that plays that
	package and that the token's learner may open, and only from inside its own folder."""

	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		self.instructor = self._create_user(f"ss-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"])
		self.learner = self._create_user(f"ss-l-{hash}@example.com", "Lee", "Learner", [])
		self.course_a = self._create_course(title=f"SCORM Serve A {hash}", instructor=self.instructor.name)
		self.course_b = self._create_course(title=f"SCORM Serve B {hash}", instructor=self.instructor.name)
		self.package_a = self._make_package(
			self.course_a.name,
			{"index.html": "<p>a-index</p>", "res/app.js": "var a = 1;", "img/logo.png": "png"},
			legacy_path=f"/scorm/{self.course_a.name}/Pkg A {hash}",
		)
		self.package_b = self._make_package(
			self.course_b.name, {"index.html": "<p>b-index</p>", "secret.html": "<p>b-secret</p>"}
		)
		self.package_c = self._make_package(self.course_a.name, {"index.html": "<p>c-index</p>"})
		self.chapter_a, self.lesson_a = self._scorm_chapter(
			self.course_a.name, f"Pkg A {hash}", self.package_a.name
		)
		self.chapter_b, _ = self._scorm_chapter(self.course_b.name, f"Pkg B {hash}", self.package_b.name)
		self.chapter_c, _ = self._scorm_chapter(
			self.course_a.name, f"Pkg C {hash}", self.package_c.name, idx=2
		)
		self._create_enrollment(self.learner.name, self.course_a.name)

		self._previous_request = getattr(frappe.local, "request", None)
		frappe.local.request = Request(EnvironBuilder(path="/scorm-play").get_environ())

	def tearDown(self):
		frappe.local.request = self._previous_request
		frappe.set_user("Administrator")
		super().tearDown()

	def _render_as(self, user, path):
		frappe.set_user(user)
		try:
			return SCORMRenderer(path=path).render()
		finally:
			frappe.set_user("Administrator")

	def _body(self, response):
		body = b"".join(response.response)
		response.close()
		return body.decode()

	def _page(self, response):
		"""An HTML file as the package wrote it, without the SCORM API put before it."""
		return self._body(response).split("</script>", 1)[1]

	def _play_path(self, user=None, package=None, lesson=None):
		"""The launch path a learner's player loads, as get_scorm_playback hands it out."""
		frappe.set_user(user or self.learner.name)
		try:
			url = get_play_url(package or self.package_a, lesson or self.lesson_a)
		finally:
			frappe.set_user("Administrator")
		return url.removeprefix("/")

	def _asset(self, relpath, **kwargs):
		return self._play_path(**kwargs).removesuffix("index.html") + relpath

	def test_a_play_token_serves_its_package_without_a_session(self):
		"""The sandboxed package loads its files with no cookie, as Guest."""
		self.assertEqual(self._page(self._render_as("Guest", self._play_path())), "<p>a-index</p>")
		self.assertEqual(self._body(self._render_as("Guest", self._asset("res/app.js"))), "var a = 1;")

	def test_the_play_url_names_the_package_not_the_course_or_title(self):
		path = self._play_path()
		self.assertRegex(path, rf"^scorm-play/[0-9a-f]{{32}}/{self.package_a.name}/index.html$")
		self.assertNotIn(self.course_a.name, path)

	def test_a_package_folder_serves_its_index(self):
		self.assertEqual(self._page(self._render_as("Guest", self._asset(""))), "<p>a-index</p>")

	def test_every_file_is_served_in_a_sandbox(self):
		for relpath in ("index.html", "res/app.js"):
			with self.subTest(relpath=relpath):
				response = self._render_as("Guest", self._asset(relpath))
				policy = response.headers.get("Content-Security-Policy")
				self.assertTrue(policy.startswith("sandbox "), policy)
				self.assertNotIn("allow-same-origin", policy)
				self.assertNotIn("allow-top-navigation", policy)
				self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")
				self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
				response.close()

	def test_only_the_lms_page_may_frame_the_launch_file(self):
		response = self._render_as("Guest", self._play_path())
		self.assertIn("frame-ancestors 'self'", response.headers["Content-Security-Policy"])
		response.close()

	def test_a_sandboxed_package_can_fetch_its_own_files(self):
		"""Its origin is opaque, so a fetch of its own JSON is cross-origin."""
		response = self._render_as("Guest", self._asset("res/app.js"))
		self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
		response.close()

	def test_nginx_streams_media_when_it_offers_to(self):
		frappe.local.request = Request(
			EnvironBuilder(path="/scorm-play", headers={"X-Use-X-Accel-Redirect": "1"}).get_environ()
		)
		media = self._render_as("Guest", self._asset("img/logo.png"))
		self.assertEqual(
			media.headers["X-Accel-Redirect"], f"/protected/private/scorm/{self.package_a.name}/img/logo.png"
		)
		self.assertTrue(media.headers["Content-Security-Policy"].startswith("sandbox "))
		script = self._render_as("Guest", self._asset("res/app.js"))
		self.assertNotIn("X-Accel-Redirect", script.headers)
		script.close()

	def test_a_play_token_reaches_no_other_package(self):
		token = self._play_path().split("/")[1]
		a, b, c = self.package_a.name, self.package_b.name, self.package_c.name
		for path in (
			f"scorm-play/{token}/{c}/index.html",
			f"scorm-play/{token}/{b}/secret.html",
			f"scorm-play/{token}/{a}/../{b}/secret.html",
			f"scorm-play/{token}/{a}/../../../../site_config.json",
		):
			with self.subTest(path=path):
				with self.assertRaises(frappe.PermissionError):
					self._render_as("Guest", path)

	def test_a_token_for_a_lesson_that_does_not_play_the_package_is_refused(self):
		"""A learner of course A holding a token minted for package B's id."""
		path = self._play_path(package=self.package_b)
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", path)

	def test_an_unknown_play_token_is_refused(self):
		for token in ("0" * 32, "not-a-token"):
			with self.subTest(token=token):
				with self.assertRaises(frappe.PermissionError):
					self._render_as("Guest", f"scorm-play/{token}/{self.package_a.name}/index.html")

	def test_a_play_token_stops_working_once_the_learner_loses_access(self):
		path = self._play_path()
		frappe.db.delete("LMS Enrollment", {"member": self.learner.name, "course": self.course_a.name})
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", path)

	def test_lost_access_stops_a_tokens_files_at_the_next_launch_or_once_the_check_expires(self):
		launch = self._play_path()
		asset = launch.removesuffix("index.html") + "res/app.js"
		self._render_as("Guest", launch)
		frappe.db.delete("LMS Enrollment", {"member": self.learner.name, "course": self.course_a.name})

		# Within ACCESS_TTL the package's other files still load, without the full check.
		with patch.object(serve, "check_access", side_effect=AssertionError):
			self.assertEqual(self._body(self._render_as("Guest", asset)), "var a = 1;")
		# The refused launch drops the cached check, so the files stop with it.
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", launch)
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", asset)

	def test_every_path_to_the_launch_file_gets_the_full_check(self):
		"""The folder or a name without .html serves the launch HTML too, so a cached check
		must not let them past lost access."""
		launch = self._play_path()
		token = launch.removeprefix(serve.PLAY_PREFIX).split("/")[0]
		self._render_as("Guest", launch)
		frappe.db.delete("LMS Enrollment", {"member": self.learner.name, "course": self.course_a.name})
		for relpath in ("", "index", "res/../index.html"):
			frappe.cache.set_value(f"{serve.get_cache_key(token)}:access", 1, expires_in_sec=60)
			with self.subTest(relpath=relpath), self.assertRaises(frappe.PermissionError):
				self._render_as("Guest", launch.removesuffix("index.html") + relpath)

	def test_a_symlink_out_of_the_package_is_refused(self):
		outside = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, outside, True)
		with open(os.path.join(outside, "secret.txt"), "w") as f:
			f.write("secret")
		os.symlink(outside, os.path.join(storage.get_package_dir(self.package_a.name), "linked"))
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", self._asset("linked/secret.txt"))

	def test_a_bad_package_id_is_refused_before_any_path_is_joined(self):
		for package in ("..", "ABC", "x" * 20, f"{self.package_a.name}/.."):
			with self.subTest(package=package):
				with self.assertRaises(frappe.PermissionError):
					storage.get_package_dir(package)

	def test_the_website_router_hands_play_urls_to_the_renderer_intact(self):
		from frappe.website.serve import get_response

		launch = "Mini Game Giải (16_9)/launcher.html"
		package = self._make_package(self.course_a.name, {launch: "<p>routed</p>"}, launch)
		_chapter, lesson = self._scorm_chapter(self.course_a.name, "Routed", package.name, idx=5)
		path = unquote("/" + self._play_path(package=package, lesson=lesson))
		frappe.set_user("Guest")
		try:
			response = get_response(path)
			missing = get_response(path.replace("launcher.html", "missing.js"))
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(response.status_code, 200)
		self.assertIn(b"<p>routed</p>", b"".join(response.response))
		self.assertEqual(missing.status_code, 404)

	def test_a_missing_file_answers_404(self):
		with self.assertRaises(frappe.PageDoesNotExistError):
			self._render_as("Guest", self._asset("missing.js"))

	def test_an_asset_at_a_wrong_relative_path_is_found_by_name(self):
		"""Packages that cite an asset from the wrong folder still play (GH 1198)."""
		self.assertEqual(self._body(self._render_as("Guest", self._asset("lib/app.js"))), "var a = 1;")

	def test_a_launch_path_with_a_query_string_plays(self):
		package = self._make_package(
			self.course_a.name,
			{"shared/launchpage.html": "<p>golf</p>"},
			"shared/launchpage.html?content=playing",
		)
		_chapter, lesson = self._scorm_chapter(self.course_a.name, "Golf", package.name, idx=3)
		url = self._play_path(package=package, lesson=lesson)
		self.assertTrue(url.endswith("/shared/launchpage.html?content=playing"), url)
		response = self._render_as("Guest", url.partition("?")[0])
		self.assertEqual(self._page(response), "<p>golf</p>")
		self.assertIn("frame-ancestors", response.headers["Content-Security-Policy"])

	def test_a_launch_path_with_spaces_and_unicode_is_quoted(self):
		launch = "Mini Game Giải Ô Chữ (16_9)/launcher.html"
		package = self._make_package(self.course_a.name, {launch: "<p>vn</p>"}, launch)
		_chapter, lesson = self._scorm_chapter(self.course_a.name, "Unicode", package.name, idx=4)
		url = self._play_path(package=package, lesson=lesson)
		self.assertNotIn(" ", url)
		# The router hands the renderer the decoded path.
		self.assertEqual(self._page(self._render_as("Guest", unquote(url))), "<p>vn</p>")

	def test_progress_is_posted_to_the_address_the_learner_opened(self):
		"""Not the configured host_name: a site reached on a custom domain would
		have every message dropped by the browser and no progress saved."""
		frappe.local.request = Request(
			EnvironBuilder(
				path="/scorm-play",
				base_url="http://learn.example.com",
				headers={"X-Forwarded-Proto": "https"},
			).get_environ()
		)
		with patch.dict(frappe.local.conf, {"host_name": "https://site.frappe.cloud"}):
			body = self._body(self._render_as("Guest", self._play_path()))
		self.assertIn('"origin": "https://learn.example.com"', body)

	def test_an_html_file_carries_the_scorm_api_and_the_learners_saved_values(self):
		frappe.get_doc(
			{
				"doctype": "LMS Course Progress",
				"member": self.learner.name,
				"course": self.course_a.name,
				"chapter": self.chapter_a.name,
				"lesson": self.lesson_a,
				"status": "Partially Complete",
				"scorm_content": "resume-at-slide-4",
				"scorm_state": '{"cmi.core.lesson_location": "slide-4"}',
			}
		).insert()

		body = self._body(self._render_as("Guest", self._play_path()))

		self.assertIn("window.API =", body)
		self.assertIn("window.API_1484_11 =", body)
		self.assertIn('"cmi.suspend_data": "resume-at-slide-4"', body)
		self.assertIn('"cmi.core.lesson_status": "incomplete"', body)
		self.assertIn('"cmi.core.lesson_location": "slide-4"', body)
		self.assertIn('"cmi.core.entry": "resume"', body)


class TestScormLegacyUrls(ScormPackageMixin, BaseTestUtils):
	"""/scorm/<course>/<folder>/... and /files/scorm/... keep working: they redirect to a play
	URL for whoever may open the package, and are refused to everyone else."""

	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		self.instructor = self._create_user(f"sl-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"])
		self.learner = self._create_user(f"sl-l-{hash}@example.com", "Lee", "Learner", [])
		self.outsider = self._create_user(f"sl-o-{hash}@example.com", "Oz", "Out", [])
		self.course = self._create_course(title=f"SCORM Legacy {hash}", instructor=self.instructor.name)
		self.folder = f"Test Scorm {hash}"
		self.package = self._make_package(
			self.course.name,
			{"index.html": "<p>x</p>", "assets/app.js": "1"},
			legacy_path=f"/scorm/{self.course.name}/{self.folder}",
		)
		self._scorm_chapter(self.course.name, "Legacy", self.package.name)
		self._create_enrollment(self.learner.name, self.course.name)
		self._previous_request = getattr(frappe.local, "request", None)
		frappe.local.request = Request(EnvironBuilder(path="/scorm").get_environ())

	def tearDown(self):
		frappe.local.request = self._previous_request
		frappe.set_user("Administrator")
		super().tearDown()

	def _render_as(self, user, path):
		frappe.set_user(user)
		try:
			return SCORMRenderer(path=path).render()
		finally:
			frappe.set_user("Administrator")

	def test_an_enrolled_learner_is_redirected_to_a_play_url(self):
		for prefix in ("scorm", "files/scorm"):
			with self.subTest(prefix=prefix):
				response = self._render_as(
					self.learner.name, f"{prefix}/{self.course.name}/{self.folder}/assets/app.js"
				)
				self.assertEqual(response.status_code, 302)
				self.assertRegex(
					response.location, rf"^/scorm-play/[0-9a-f]{{32}}/{self.package.name}/assets/app.js$"
				)

	def test_the_redirect_target_serves_the_file(self):
		response = self._render_as(self.learner.name, f"scorm/{self.course.name}/{self.folder}/assets/app.js")
		served = self._render_as("Guest", response.location.removeprefix("/"))
		self.assertEqual(b"".join(served.response), b"1")
		served.close()

	def test_someone_who_may_not_open_it_is_refused(self):
		for user in (self.outsider.name, "Guest"):
			with self.subTest(user=user):
				with self.assertRaises(frappe.PermissionError):
					self._render_as(user, f"scorm/{self.course.name}/{self.folder}/index.html")

	def test_an_unknown_or_case_variant_folder_is_not_found(self):
		for folder in ("nope", self.folder.upper()):
			with self.subTest(folder=folder):
				with self.assertRaises(frappe.PageDoesNotExistError):
					self._render_as(self.learner.name, f"scorm/{self.course.name}/{folder}/index.html")

	def test_files_scorm_urls_redirect_before_routing(self):
		"""/files/ is answered by the file server, never the page renderers."""
		frappe.local.request = Request(
			EnvironBuilder(path=f"/files/scorm/{self.course.name}/{self.folder}/index.html").get_environ()
		)
		frappe.set_user(self.learner.name)
		with self.assertRaises(serve.HTTPException) as caught:
			serve.redirect_old_file_urls()
		self.assertEqual(caught.exception.response.status_code, 302)


class TestScormBridgeInjection(BaseTestUtils):
	def test_the_api_goes_in_before_the_packages_own_scripts(self):
		cases = {
			b"<!DOCTYPE html><html><head><script src=a.js></script></head></html>": b"<head>",
			b"<!doctype html><html lang=en><body>x</body></html>": b"<html lang=en>",
			b"<!DOCTYPE html><p>x</p>": b"<!DOCTYPE html>",
		}
		for html, after in cases.items():
			with self.subTest(html=html):
				out = inject_bridge(html, "Guest", None)
				head, _, rest = out.partition(after)
				self.assertTrue(rest.startswith(b"<script>"), out)
				self.assertTrue(out.endswith(html[len(head) + len(after) :]))

	def test_saved_values_cannot_close_the_script(self):
		with patch(
			"lms.lms.scorm.tracking.get_initial_values", return_value={"cmi.suspend_data": "</script><b>x"}
		):
			out = inject_bridge(b"<p>x</p>", "Guest", None)
		self.assertEqual(out.count(b"</script>"), 1)


class TestScormRendererClaim(BaseTestUtils):
	def test_claims_scorm_routes(self):
		for path in (
			"scorm/course/chapter/index.html",
			"/scorm/course/chapter",
			"scorm-play/token/p/i.html",
			"files/scorm/course/chapter/index.html",
		):
			with self.subTest(path=path):
				self.assertTrue(SCORMRenderer(path=path).can_render())

	def test_leaves_other_routes_alone(self):
		for path in (
			"guides/scorm/intro",
			"my-scorm/guide",
			"scormish/page",
			"blog/scorm/x/y",
			"files/x.png",
		):
			with self.subTest(path=path):
				self.assertFalse(SCORMRenderer(path=path).can_render())
