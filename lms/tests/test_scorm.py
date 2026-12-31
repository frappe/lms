import os
import shutil
import stat
import tempfile
import time
import zipfile
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.compat import hash_sid
from lms.lms.doctype.course_chapter.course_chapter import get_course_outline, get_scorm_playback
from lms.lms.doctype.lms_enrollment import lms_enrollment
from lms.lms.lessons.completion import save_progress, save_scorm_progress
from lms.lms.lessons.editing import upsert_chapter
from lms.lms.lessons.page import get_lesson
from lms.lms.scorm import manifest, package, serve, storage
from lms.lms.scorm.serve import HTML_START_BYTES, get_play_url, inject_bridge
from lms.lms.scorm.tracking import (
	MAX_SITE_KEYS,
	MAX_VALUE,
	SITE_DATA_HOOK,
	get_initial_values,
	is_complete,
	parse_duration,
)
from lms.page_renderers import SCORMRenderer
from lms.tests.scorm_helpers import (
	LAUNCH_FILE,
	MANIFEST_12,
	RATIO_BOMB,
	ScormChapterFixture,
	ScormPackageMixin,
	make_package_zip,
	make_zip,
)
from lms.tests.test_helpers import BaseTestUtils

NS = 'xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2"'


SITE_DATA_REPORTS = []


def record_site_data(**report):
	"""A site's lms_scorm_data_handlers hook, for the tests."""
	SITE_DATA_REPORTS.append(report)


def symlink_member(name="link", target="/etc/passwd"):
	info = zipfile.ZipInfo(name)
	info.external_attr = (stat.S_IFLNK | 0o777) << 16
	return info, target


class TestScormExtraction(ScormPackageMixin, BaseTestUtils):
	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		self.instructor = self._create_user(f"sx-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"])
		self.course = self._create_course(title=f"SCORM Extract {hash}", instructor=self.instructor.name)
		self.staging = os.path.join(storage.get_root(), storage.STAGING)
		self.before = set(os.listdir(self.staging)) if os.path.isdir(self.staging) else set()

	def _record(self, content: bytes):
		doc = frappe.get_doc(
			{
				"doctype": "LMS SCORM Package",
				"course": self.course.name,
				"package_file": self._make_file(content).name,
				"status": "Processing",
			}
		).insert()
		self.addCleanup(shutil.rmtree, storage.get_package_dir(doc.name), True)
		return doc

	def _process(self, content: bytes):
		doc = self._record(content)
		package.process(doc.name)
		return frappe.get_doc("LMS SCORM Package", doc.name)

	def _assert_failed(self, content: bytes, message=""):
		doc = self._process(content)
		self.assertEqual(doc.status, "Failed")
		self.assertIn(message, doc.error)
		self.assertFalse(os.path.exists(storage.get_package_dir(doc.name)))
		after = set(os.listdir(self.staging)) if os.path.isdir(self.staging) else set()
		self.assertEqual(after, self.before, "a refused package left a staging folder")
		return doc

	def test_a_package_extracts_into_its_own_folder_and_reads_its_manifest(self):
		doc = self._process(make_package_zip("player/index.html"))
		self.assertEqual(doc.status, "Ready")
		self.assertEqual(doc.launch_path, "player/index.html")
		self.assertEqual(doc.manifest_path, "imsmanifest.xml")
		self.assertEqual(doc.file_count, 2)
		self.assertEqual(len(doc.sha256), 64)
		self.assertTrue(os.path.isfile(os.path.join(storage.get_package_dir(doc.name), "player/index.html")))

	def test_the_id_comes_from_no_title_or_file_name(self):
		doc = self._record(make_package_zip())
		self.assertRegex(doc.name, r"^[0-9a-f]{20}$")
		self.assertNotIn(self.course.name, doc.name)

	def test_hostile_member_names_are_refused(self):
		for case, name in {
			"zip_slip": "../../evil.html",
			"nested_slip": "a/../../evil.html",
			"absolute": "/tmp/evil.html",
			"drive_letter": "C:/evil.html",
			"windows_slip": "..\\..\\evil.html",
			"windows_nested_slip": "player\\..\\..\\evil.html",
			"windows_drive": "C:\\evil.html",
			"dot_segment": "a/./b.html",
		}.items():
			with self.subTest(case=case):
				self._assert_failed(
					make_package_zip(extra=[(name, "<script>pwn</script>")]), "Invalid file path"
				)

	def test_a_failed_write_shows_no_path_of_the_server(self):
		with patch.object(storage, "extract", side_effect=OSError(36, "File name too long", "/srv/site/x")):
			doc = self._assert_failed(make_package_zip(), "could not be extracted")
		self.assertNotIn("/srv", doc.error)

	def test_symlinks_and_device_files_are_refused(self):
		fifo = zipfile.ZipInfo("pipe")
		fifo.external_attr = (stat.S_IFIFO | 0o644) << 16
		device = zipfile.ZipInfo("disk")
		device.external_attr = (stat.S_IFBLK | 0o644) << 16
		for case, member in {"symlink": symlink_member(), "fifo": (fifo, ""), "device": (device, "")}.items():
			with self.subTest(case=case):
				self._assert_failed(make_package_zip(extra=[member]), "link or special file")

	def test_too_many_members_is_refused(self):
		with patch.object(storage, "MAX_MEMBERS", 5):
			self._assert_failed(
				make_package_zip(extra=[(f"p/{i}", b"") for i in range(5)]), "more than 5 files"
			)

	def test_a_member_compressed_past_the_ratio_is_refused(self):
		self._assert_failed(make_package_zip(extra=[("bomb.bin", RATIO_BOMB)]), "compressed too heavily")

	def test_a_launch_href_outside_the_package_fails(self):
		self._assert_failed(make_package_zip(href="../../../etc/passwd"), "Invalid file path")
		for href in ("../../etc/passwd", "%2e%2e/%2e%2e/etc/passwd", "%2Fetc/passwd"):
			content = make_zip([("imsmanifest.xml", MANIFEST_12.format(href=href)), ("x.html", "x")])
			with self.subTest(href=href):
				self._assert_failed(content, "inside the package")


class TestScormManifestParsing(BaseTestUtils):
	"""A hostile imsmanifest.xml must not read files or expand without bound."""

	def _parse(self, xml):
		return manifest.parse_manifest(xml.encode())

	def test_an_external_entity_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "manifest could not be read"):
			self._parse(
				'<?xml version="1.0"?>\n'
				'<!DOCTYPE manifest [ <!ENTITY xxe SYSTEM "file:///etc/hostname"> ]>\n'
				f'<manifest {NS}><resource adlcp:scormtype="sco" href="&xxe;"/></manifest>'
			)

	def test_entity_amplification_is_refused_quickly(self):
		entities = '<!ENTITY a "AAAAAAAAAA">\n'
		previous = "a"
		for i in range(1, 8):
			current = chr(ord("a") + i)
			entities += f'<!ENTITY {current} "{("&" + previous + ";") * 10}">\n'
			previous = current
		start = time.time()
		with self.assertRaisesRegex(frappe.ValidationError, "manifest could not be read"):
			self._parse(
				f'<?xml version="1.0"?>\n<!DOCTYPE manifest [\n{entities}]>\n'
				f'<manifest {NS}><resource adlcp:scormtype="sco" href="&{previous};"/></manifest>'
			)
		self.assertLess(time.time() - start, 5)

	def test_a_manifest_linked_outside_the_package_is_refused(self):
		with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as root:
			target = os.path.join(outside, "imsmanifest.xml")
			with open(target, "w") as file:
				file.write("<manifest/>")
			os.symlink(target, os.path.join(root, "imsmanifest.xml"))

			with self.assertRaisesRegex(frappe.ValidationError, "inside the package"):
				manifest.read_manifest(root)

	def test_a_migrated_package_keeps_its_launch_path_and_gets_its_mastery_score(self):
		xml = (
			f"<manifest {NS}><organizations><organization><item identifierref='r1'>"
			"<adlcp:masteryscore>80</adlcp:masteryscore></item></organization></organizations>"
			"<resources><resource identifier='r1' href='index.html'/></resources></manifest>"
		)
		with tempfile.TemporaryDirectory() as root:
			for name, text in (("imsmanifest.xml", xml), ("index.html", "ok")):
				# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a test fixture path
				with open(os.path.join(root, name), "w") as f:
					f.write(text)
			values = package.read_package_manifest(root, "index.html?theme=1")
		self.assertEqual(values["mastery_score"], 80)
		self.assertNotIn("launch_path", values)


class TestScormServing(ScormPackageMixin, BaseTestUtils):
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

	def test_a_large_page_is_streamed_whole_after_its_start(self):
		page = f"<html><head></head>{'x' * 2 * HTML_START_BYTES}</html>"
		self._write(self.package_a.name, "large.html", page)
		response = self._render_as("Guest", self._asset("large.html"))
		length, parts = response.content_length, list(response.response)
		response.close()
		body = b"".join(parts).decode()
		self.assertEqual(length, len(body))
		self.assertLess(max(len(part) for part in parts), 2 * HTML_START_BYTES)
		self.assertTrue(body.startswith("<html><head><script>"))
		self.assertEqual(body.split("</script>", 1)[1], page.removeprefix("<html><head>"))

	def test_every_file_is_served_in_a_sandbox(self):
		for relpath in ("index.html", "res/app.js"):
			with self.subTest(relpath=relpath):
				response = self._render_as("Guest", self._asset(relpath))
				policy = response.headers.get("Content-Security-Policy")
				self.assertTrue(policy.startswith("sandbox "), policy)
				self.assertNotIn("allow-same-origin", policy)
				self.assertNotIn("allow-top-navigation", policy)
				self.assertNotIn("allow-popups-to-escape-sandbox", policy)
				self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")
				self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
				response.close()

	def test_only_the_lms_page_may_frame_the_launch_file(self):
		response = self._render_as("Guest", self._play_path())
		self.assertIn("frame-ancestors 'self'", response.headers["Content-Security-Policy"])
		response.close()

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

	def test_a_play_token_stops_working_once_the_learner_loses_access(self):
		path = self._play_path()
		frappe.db.delete("LMS Enrollment", {"member": self.learner.name, "course": self.course_a.name})
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", path)

	def test_a_play_token_ends_with_the_login_it_was_made_in(self):
		sessions = frappe.qb.DocType("Sessions")
		sid = frappe.generate_hash()
		columns = (sessions.sid, sessions.user, sessions.status, sessions.lastupdate)
		row = (hash_sid(sid), self.learner.name, "Active", now_datetime())
		frappe.qb.into(sessions).columns(*columns).insert(*row).run()
		frappe.set_user(self.learner.name)
		frappe.session.sid = sid
		path = get_play_url(self.package_a, self.lesson_a).removeprefix("/")
		frappe.set_user("Administrator")
		self.assertEqual(self._page(self._render_as("Guest", path)), "<p>a-index</p>")
		is_this_login = sessions.sid == hash_sid(sid)
		expired = add_days(now_datetime(), -365)
		for end_login in (
			frappe.qb.update(sessions).set(sessions.lastupdate, expired).where(is_this_login),
			frappe.qb.from_(sessions).delete().where(is_this_login),
		):
			end_login.run()
			with self.subTest(end_login=str(end_login)), self.assertRaises(frappe.PermissionError):
				self._render_as("Guest", path)

	def test_a_play_token_without_a_login_ends_sooner(self):
		for user, ttl in ((self.learner.name, serve.API_PLAY_TOKEN_TTL), ("Guest", serve.PLAY_TOKEN_TTL)):
			frappe.set_user(user)
			with self.subTest(user=user), patch.object(frappe.cache, "set_value") as set_value:
				serve.get_play_prefix(self.package_a.name, self.lesson_a)
				self.assertEqual(set_value.call_args.kwargs["expires_in_sec"], ttl)

	def test_a_play_token_stops_working_once_the_account_is_disabled(self):
		path = self._play_path()
		frappe.db.set_value("User", self.learner.name, "enabled", 0)
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", path)

	def test_a_symlink_out_of_the_package_is_refused(self):
		outside = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, outside, True)
		with open(os.path.join(outside, "secret.txt"), "w") as f:
			f.write("secret")
		os.symlink(outside, os.path.join(storage.get_package_dir(self.package_a.name), "linked"))
		with self.assertRaises(frappe.PermissionError):
			self._render_as("Guest", self._asset("linked/secret.txt"))

	def test_a_bad_package_id_is_refused_before_any_path_is_joined(self):
		for name in ("..", "ABC", "x" * 20, f"{self.package_a.name}/.."):
			with self.subTest(package=name):
				with self.assertRaises(frappe.PermissionError):
					storage.get_package_dir(name)


class TestScormBridgeInjection(BaseTestUtils):
	def test_saved_values_cannot_close_the_script(self):
		with patch(
			"lms.lms.scorm.tracking.get_initial_values", return_value={"cmi.suspend_data": "</script><b>x"}
		):
			out = inject_bridge(b"<p>x</p>", "Guest", None)
		self.assertEqual(out.count(b"</script>"), 1)

	def test_unclosed_tags_are_searched_once(self):
		page = b"<head" * 50_000
		started = time.monotonic()
		self.assertTrue(inject_bridge(page, "Guest", None).endswith(b"</script>" + page))
		self.assertLess(time.monotonic() - started, 1)


class TestScormPlayback(ScormChapterFixture):
	def _playback(self, label):
		frappe.set_user(getattr(self, label).name)
		try:
			return get_scorm_playback(self.chapter.name)
		finally:
			frappe.set_user("Administrator")

	def test_an_unenrolled_account_is_told_it_may_not_play(self):
		answer = self._playback("outsider")
		self.assertIsNone(
			answer["launch_file"],
			"the endpoint handed the launch file to an account enrolled in nothing",
		)
		self.assertEqual(answer["can_access"], 0)
		self.assertEqual(answer["locked"], 0)

	def test_the_lesson_page_names_the_scorm_chapter_only_to_those_who_may_open_it(self):
		for label, expected in (("outsider", None), ("learner", self.chapter.name)):
			frappe.set_user(getattr(self, label).name)
			page = get_lesson(self.course.name, 2, 1)
			self.assertEqual(page.get("chapter_name"), expected, label)

	def test_a_locked_chapter_withholds_the_launch_file_from_its_own_student(self):
		frappe.db.set_value("LMS Course", self.course.name, "enforce_lesson_completion", 1)
		answer = self._playback("learner")
		self.assertEqual(answer["locked"], 1)
		self.assertIsNone(
			answer["launch_file"],
			"the endpoint handed the launch file out for a chapter the gate has not opened",
		)


class TestCourseOutlineScormScope(ScormChapterFixture):
	def setUp(self):
		super().setUp()
		self.lesson_less_chapter = self._create_lesson_less_scorm_chapter()
		self.guest_access = frappe.db.get_single_value("LMS Settings", "allow_guest_access")
		self._set_guest_access(1)

	def tearDown(self):
		self._set_guest_access(self.guest_access)
		super().tearDown()

	def _set_guest_access(self, value):
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")

	def _create_lesson_less_scorm_chapter(self):
		chapter = self._create_chapter(f"SCORM No Lesson {frappe.generate_hash(length=6)}", self.course.name)
		chapter.update(
			{
				"is_scorm_package": 1,
				"scorm": self.scorm,
				"scorm_package": self.package,
				"launch_file": LAUNCH_FILE,
			}
		)
		chapter.save()
		self._create_chapter_reference(self.course.name, chapter.name, idx=3)
		return chapter

	def _outline(self, label, progress=False):
		frappe.set_user("Guest" if label == "guest" else getattr(self, label).name)
		try:
			return {row.name: row for row in get_course_outline(self.course.name, progress=progress)}
		finally:
			frappe.set_user("Administrator")

	def _scorm_rows(self, label, progress=False):
		outline = self._outline(label, progress=progress)
		return [outline[self.chapter.name], outline[self.lesson_less_chapter.name]]

	def test_a_logged_out_visitor_receives_no_package_location(self):
		"""The route as measured: `allow_guest_access` on, no account, both fields served."""
		for row in self._scorm_rows("guest"):
			self.assertIsNone(row.scorm_package, "the outline handed a package record to a Guest session")
			self.assertNotIn("launch_file", row)

	def test_an_enrolled_student_receives_no_package_location_either(self):
		for row in self._scorm_rows("learner"):
			self.assertIsNone(row.scorm_package)
			self.assertNotIn("launch_file", row)


class ScormChapterTestBase(ScormPackageMixin, BaseTestUtils):
	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6).lower()
		self.creator = self._create_user(f"spc-c-{hash}@example.com", "Cara", "Creator", ["LMS Instructor"])
		self.course = self._create_course(title=f"SCORM Packages {hash}", instructor=self.creator.name)
		# Extraction is a background job; these cases are about what the request does.
		enqueue = patch("frappe.enqueue")
		self.enqueue = enqueue.start()
		self.addCleanup(enqueue.stop)


class TestScormUploads(ScormChapterTestBase):
	def setUp(self):
		super().setUp()
		frappe.set_user(self.creator.name)
		self.file = self._make_file(make_package_zip(), "pkg.zip")
		frappe.set_user("Administrator")

	def _upsert(self, title, file=None, name=None):
		frappe.set_user(self.creator.name)
		try:
			return upsert_chapter(
				title, self.course.name, True, {"name": (file or self.file).name}, name=name
			)
		finally:
			frappe.set_user("Administrator")

	def test_deleting_a_chapter_deletes_its_package_and_zip_unless_linked_elsewhere(self):
		kept = self._upsert("Kept")
		other = self._upsert("Sharer")
		frappe.db.set_value("Course Chapter", other.name, "scorm", kept.scorm)
		frappe.set_user(self.creator.name)
		dropped = self._upsert("Dropped", self._make_file(make_package_zip("start.html"), "v2.zip"))
		dropped_file = frappe.db.get_value("LMS SCORM Package", dropped.scorm, "package_file")

		frappe.delete_doc("Course Chapter", kept.name)
		frappe.delete_doc("Course Chapter", dropped.name)

		self.assertTrue(frappe.db.exists("LMS SCORM Package", kept.scorm))
		self.assertTrue(frappe.db.exists("File", self.file.name))
		self.assertFalse(frappe.db.exists("LMS SCORM Package", dropped.scorm))
		self.assertFalse(frappe.db.exists("File", dropped_file))

	def test_a_chapter_takes_no_package_of_another_course(self):
		chapter = self._upsert("Own")
		other = self._create_course(f"Other {frappe.generate_hash(length=6)}", self.creator.name)
		chapter.scorm = self._make_package(other.name).name
		with self.assertRaises(frappe.PermissionError):
			chapter.save()

	def _public_zip_of_another_user(self):
		other = self._create_user("spc-other@example.com", "Otto", "Other", ["LMS Instructor"])
		frappe.set_user(other.name)
		file = frappe.get_doc(
			{"doctype": "File", "file_name": "public.zip", "is_private": 0, "content": make_package_zip()}
		).insert()
		frappe.set_user("Administrator")
		return file

	def test_an_author_cannot_insert_a_package_directly(self):
		frappe.set_user(self.creator.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				frappe.client.insert(
					{
						"doctype": "LMS SCORM Package",
						"course": self.course.name,
						"package_file": self.file.name,
						"status": "Ready",
						"launch_path": "index.html",
					}
				)
		finally:
			frappe.set_user("Administrator")

	def test_another_users_public_zip_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self._upsert("Borrowed", self._public_zip_of_another_user())

	def test_a_hostile_replacement_is_refused_and_the_working_package_stays(self):
		chapter = self._upsert("Working")
		frappe.set_user(self.creator.name)
		evil = self._make_file(make_zip([("../../evil.html", "<script>pwn</script>")]), "evil.zip")
		with self.assertRaises(frappe.ValidationError):
			self._upsert("Working", evil, name=chapter.name)
		self.assertEqual(frappe.db.get_value("Course Chapter", chapter.name, "scorm"), chapter.scorm)


class TestScormCompletionRule(BaseTestUtils):
	def test_the_rule(self):
		cases = [
			({"cmi.core.lesson_status": "passed"}, 0, True),
			({"cmi.core.lesson_status": "completed"}, 0, True),
			({"cmi.completion_status": "completed"}, 0, True),
			({"cmi.success_status": "passed"}, 0, True),
			({"cmi.core.lesson_status": "incomplete"}, 0, False),
			({"cmi.core.lesson_status": "failed"}, 0, False),
			({"cmi.completion_status": "completed", "cmi.success_status": "failed"}, 0, False),
			({"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "70"}, 80, False),
			({"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "85"}, 80, True),
			({"cmi.completion_status": "completed", "cmi.score.scaled": "0.9"}, 80, True),
			({"cmi.completion_status": "completed", "cmi.score.scaled": "0.58"}, 58, True),
			({"cmi.completion_status": "completed"}, 80, False),
			({}, 0, False),
		]
		for state, mastery, expected in cases:
			with self.subTest(state=state, mastery=mastery):
				self.assertEqual(is_complete(state, mastery), expected)


class TestScormTime(BaseTestUtils):
	def test_both_time_formats_parse_to_seconds(self):
		cases = [
			("0001:02:03.5", 3723.5),
			("00:00:07", 7),
			("PT1H30M", 5400),
			("P1DT2.25S", 86402.25),
			("PT", None),
			("P", None),
			("1h", None),
			("", None),
			("P" + "9" * 400 + "Y", None),
		]
		for value, seconds in cases:
			with self.subTest(value=value):
				self.assertEqual(parse_duration(value), seconds)


class TestScormProgress(ScormPackageMixin, BaseTestUtils):
	"""The learner's browser reports CMI values; the server decides completion from them."""

	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		self.learner = self._create_user(f"st-l-{hash}@example.com", "Lee", "Learner", []).name
		instructor = self._create_user(f"st-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"]).name
		self.course = self._create_course(title=f"SCORM Tracking {hash}", instructor=instructor).name
		self.package = self._make_package(self.course, mastery_score=80)
		self.chapter, self.lesson = self._scorm_chapter(self.course, f"Tracked {hash}", self.package.name)
		self._create_enrollment(self.learner, self.course)
		original_capture = lms_enrollment.capture
		lms_enrollment.capture = lambda *a, **k: None
		self.addCleanup(setattr, lms_enrollment, "capture", original_capture)
		frappe.set_user(self.learner)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _progress(self):
		return frappe.db.get_value(
			"LMS Course Progress",
			{"member": self.learner, "lesson": self.lesson},
			["status", "scorm_content", "scorm_state"],
			as_dict=True,
		)

	def report_site_data(self, values):
		"""Post `values` as the session user with record_site_data registered; what it received."""
		get_hooks = frappe.get_hooks

		def hooks(hook=None, *args, **kwargs):
			if hook == SITE_DATA_HOOK:
				return [f"{__name__}.record_site_data"]
			return get_hooks(hook, *args, **kwargs)

		SITE_DATA_REPORTS.clear()
		with patch.object(frappe, "get_hooks", hooks):
			save_scorm_progress(self.lesson, values=values)
		return SITE_DATA_REPORTS

	def test_untracked_cmi_values_reach_the_site_hook_bounded_and_are_not_stored(self):
		values = {
			"cmi.core.lesson_location": "3",
			"cmi.core.session_time": "00:01:00",
			"cmi.suspend_data": "slide-3",
			"cmi.interactions.0.id": "q1",
			"cmi.comments": "x" * (MAX_VALUE + 10),
			"adl.nav.request": "continue",
			"lms.past_seconds": "999",
			**{f"cmi.objectives.{i}.id": str(i) for i in range(MAX_SITE_KEYS + 5)},
		}
		(report,) = self.report_site_data(values)
		self.assertEqual((report["member"], report["lesson"]), (self.learner, self.lesson))
		self.assertEqual(report["enrollment"].member, self.learner)
		received = report["values"]
		self.assertEqual(len(received), MAX_SITE_KEYS)
		self.assertEqual(received["cmi.interactions.0.id"], "q1")
		self.assertEqual(len(received["cmi.comments"]), MAX_VALUE)
		self.assertFalse(
			{"cmi.core.lesson_location", "cmi.core.session_time", "cmi.suspend_data"} & set(received)
		)
		self.assertTrue(all(key.startswith("cmi.") for key in received))
		state = frappe.parse_json(self._progress().scorm_state)
		self.assertNotIn("cmi.interactions.0.id", state)
		self.assertEqual(state["cmi.core.lesson_location"], "3")

	def test_the_site_hook_hears_only_the_callers_own_open_lesson(self):
		outsider = self._create_user(
			f"st-o-{frappe.generate_hash(length=6)}@example.com", "Out", "Sider", []
		).name
		frappe.set_user(outsider)
		self.assertEqual(self.report_site_data({"cmi.interactions.0.id": "q1"}), [])

	def test_a_bare_is_complete_never_completes(self):
		save_scorm_progress(self.lesson, is_complete=True)
		self.assertEqual(self._progress().status, "Partially Complete")

	def test_only_the_packages_own_report_completes_its_lesson(self):
		save_progress(self.lesson)
		self.assertFalse(self._progress())
		save_scorm_progress(
			self.lesson, values={"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "99"}
		)
		self.assertEqual(self._progress().status, "Complete")

	def test_a_lesson_the_player_does_not_play_takes_no_scorm_progress(self):
		frappe.set_user("Administrator")
		leftover = self._create_lesson("Leftover", self.chapter.name, self.course).name
		self._create_lesson_reference(self.chapter.name, leftover)
		frappe.db.set_value("Lesson Reference", {"parent": self.chapter.name, "lesson": leftover}, "idx", 2)
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.ValidationError):
			save_scorm_progress(leftover, values={"cmi.core.lesson_status": "passed"})
		self.assertFalse(
			frappe.db.exists("LMS Course Progress", {"member": self.learner, "lesson": leftover})
		)

	def test_a_locked_lesson_is_refused(self):
		frappe.set_user("Administrator")
		intro = self._create_chapter("Intro", self.course)
		self._create_chapter_reference(self.course, intro.name, idx=0)
		frappe.db.set_value(
			"Chapter Reference", {"parent": self.course, "chapter": self.chapter.name}, "idx", 2
		)
		intro_lesson = self._create_lesson("Intro lesson", intro.name, self.course)
		self._create_lesson_reference(intro.name, intro_lesson.name)
		frappe.db.set_value("LMS Course", self.course, "enforce_lesson_completion", 1)
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			save_scorm_progress(
				self.lesson, values={"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "99"}
			)

	def test_a_session_user_in_another_case_records_progress_in_a_sequential_course(self):
		"""#3424: Lee.Learner@... for the stored lee.learner@... got a 403 on every report."""
		frappe.db.set_value("LMS Course", self.course, "enforce_lesson_completion", 1)
		self._log_in(self.learner.capitalize())
		save_scorm_progress(
			self.lesson, values={"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "99"}
		)
		self.assertEqual(self._progress().status, "Complete")

	def test_session_time_adds_up_across_visits_and_reads_back_as_total_time(self):
		"""#2329: cmi.session_time and cmi.core.session_time were dropped."""
		save_scorm_progress(self.lesson, values={"cmi.core.session_time": "00:05:00"}, session="one")
		save_scorm_progress(self.lesson, values={"cmi.core.session_time": "00:10:00"}, session="one")
		save_scorm_progress(self.lesson, values={"cmi.session_time": "PT2M"}, session="two")
		spent = frappe.db.get_value(
			"LMS Course Progress", {"member": self.learner, "lesson": self.lesson}, "time_spent"
		)
		self.assertEqual(spent, 12 * 60)
		values = get_initial_values(self.learner, self.lesson)
		self.assertEqual(values["cmi.core.total_time"], "0000:12:00.00")
		self.assertEqual(values["cmi.total_time"], "PT720.0S")
		self.assertNotIn("cmi.session_time", values)
		self.assertNotIn("lms.session", values)

	def test_two_open_tabs_count_their_time_once_and_a_visit_counts_a_day_at_most(self):
		save_scorm_progress(self.lesson, values={"cmi.core.session_time": "00:10:00"}, session="a")
		save_scorm_progress(self.lesson, values={"cmi.core.session_time": "00:01:00"}, session="b")
		save_scorm_progress(self.lesson, values={"cmi.core.session_time": "00:11:00"}, session="a")
		spent = lambda: frappe.db.get_value(  # noqa: E731
			"LMS Course Progress", {"member": self.learner, "lesson": self.lesson}, "time_spent"
		)
		self.assertEqual(spent(), 12 * 60)
		save_scorm_progress(self.lesson, values={"cmi.session_time": "P99999999Y"}, session="c")
		self.assertEqual(spent(), 12 * 60 + 86400)

	def test_time_spent_reviewing_a_completed_lesson_still_counts(self):
		save_scorm_progress(
			self.lesson,
			values={"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "99"},
			session="one",
		)
		save_scorm_progress(self.lesson, values={"cmi.core.session_time": "00:01:00"}, session="one")
		progress = frappe.db.get_value(
			"LMS Course Progress", {"member": self.learner, "lesson": self.lesson}, ["status", "time_spent"]
		)
		self.assertEqual(progress, ("Complete", 60))

	def test_a_2004_package_resumes_where_it_stopped_and_completes_the_course(self):
		"""#2021: SCORM 2004 completion left progress at 0%, and a resumed lesson had no place."""
		save_scorm_progress(self.lesson, values={"cmi.suspend_data": "slide-3", "cmi.location": "3"})
		values = get_initial_values(self.learner, self.lesson)
		self.assertEqual((values["cmi.entry"], values["cmi.suspend_data"]), ("resume", "slide-3"))
		self.assertEqual(values["cmi.location"], "3")
		progress = save_scorm_progress(
			self.lesson, values={"cmi.completion_status": "completed", "cmi.score.scaled": "0.9"}
		)
		self.assertEqual((progress, self._progress().status), (100, "Complete"))
