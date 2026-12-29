import base64
import io
import json
import os
import zipfile
from unittest.mock import patch

import frappe

from lms.lms.course_transfer import archive as course_archive
from lms.lms.course_transfer import exporter
from lms.lms.course_transfer.archive import asset_member_path, is_safe_zip_member
from lms.lms.course_transfer.exporter import export_course_as_zip
from lms.lms.course_transfer.import_people import AmbiguousPersonError, get_local_user
from lms.lms.course_transfer.importer import import_course_from_zip, import_course_zip
from lms.lms.doctype.course_lesson import course_lesson
from lms.lms.doctype.course_lesson.course_lesson import serve_resource
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils, delete_error_logs_on_cleanup

ONE_PIXEL_PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class TestCourseImport(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.importer = cls._user("Importer", Role.SYSTEM_MANAGER)
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.moderator = cls._user("Moderator", Role.MODERATOR)

	def setUp(self):
		super().setUp()
		delete_error_logs_on_cleanup(self)
		self.hash = frappe.generate_hash(length=8).lower()
		self.title = f"Imported {self.hash}"

	def archive(self, members=(), compression=zipfile.ZIP_DEFLATED):
		path = frappe.get_site_path("private", "files", f"import-{self.hash}.zip")
		course = {"title": self.title, "short_introduction": "x", "description": "x"}
		with zipfile.ZipFile(path, "w", compression=compression) as zf:
			zf.writestr(
				"course.json", json.dumps({**course, "instructors": [{"instructor": self.instructor}]})
			)
			for name, content in members:
				zf.writestr(name, content)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return path

	def upload(self, user, path):
		frappe.set_user(user)
		with open(path, "rb") as f:
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
			file = frappe.get_doc(
				{"doctype": "File", "file_name": os.path.basename(path), "content": f.read(), "is_private": 1}
			).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		return file.file_url

	def assert_refused(self, error, call):
		with self.assertRaises(error):
			call()
		self.assertFalse(frappe.db.exists("LMS Course", {"title": self.title}))

	def test_only_a_system_manager_imports_and_only_their_own_upload(self):
		for user in (self.instructor, self.moderator):
			url = self.upload(user, self.archive())
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assert_refused(frappe.PermissionError, lambda url=url: import_course_from_zip(url))
		url = self.upload(self.instructor, self.archive())
		frappe.set_user(self.importer)
		self.assert_refused(frappe.PermissionError, lambda: import_course_from_zip(url))

	def test_an_archive_that_expands_without_bound_is_refused(self):
		bombs = {
			"too many members": [(f"padding/{i}", b"") for i in range(course_archive.MAX_ARCHIVE_MEMBERS)],
			"compression ratio": [("padding.bin", b"\0" * (5 * 1024 * 1024))],
		}
		for case, members in bombs.items():
			path = self.archive(members)
			with self.subTest(case=case):
				self.assert_refused(
					frappe.ValidationError,
					lambda path=path: import_course_zip(f"/private/files/{os.path.basename(path)}"),
				)

	def test_member_names_cannot_leave_the_archive(self):
		for name in ("..", "/etc/passwd", "assets/../../../etc/passwd", "assets\\logo.png", "assets//x.png"):
			with self.subTest(name=name):
				self.assertFalse(is_safe_zip_member(name))
		for name in ("course.json", "assets/nested/logo.png"):
			self.assertTrue(is_safe_zip_member(name))

	def test_an_active_document_asset_is_refused(self):
		"""A public /files/payload.html or .svg would be stored XSS on the LMS origin."""
		for asset in ("payload.html", "payload.svg", "payload.js"):
			path = self.archive([(f"assets/{asset}", b"<script>alert(1)</script>")])
			frappe.set_user(self.importer)
			with self.subTest(asset=asset):
				self.assert_refused(
					frappe.ValidationError,
					lambda path=path: import_course_zip(f"/private/files/{os.path.basename(path)}"),
				)
			self.assertFalse(frappe.db.exists("File", {"file_name": asset}))

	def test_an_imported_asset_keeps_the_privacy_of_the_url_citing_it(self):
		private, public = f"secret-{self.hash}.png", f"banner-{self.hash}.png"
		content = json.dumps(
			{
				"blocks": [
					{"type": "upload", "data": {"file_url": f"/private/files/{private}"}},
					{"type": "upload", "data": {"file_url": f"/files/{public}"}},
				]
			}
		)
		path = self.archive(
			[
				("chapters/c.json", json.dumps({"name": "c", "title": "Chapter"})),
				("lessons/l.json", json.dumps({"title": "Lesson", "chapter": "c", "content": content})),
				(f"assets/{private}", ONE_PIXEL_PNG),
				(f"assets/{public}", ONE_PIXEL_PNG),
			]
		)
		frappe.set_user(self.importer)
		import_course_zip(f"/private/files/{os.path.basename(path)}")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("File", {"file_name": private}, "is_private"), 1)
		self.assertEqual(frappe.db.get_value("File", {"file_name": public}, "is_private"), 0)

	def lesson_members(self, *urls):
		blocks = [{"type": "upload", "data": {"file_url": url}} for url in urls]
		lesson = {"title": "Lesson", "chapter": "c", "content": json.dumps({"blocks": blocks})}
		return [
			("chapters/c.json", json.dumps({"name": "c", "title": "Chapter", "lessons": [{"lesson": "l"}]})),
			("lessons/l.json", json.dumps({**lesson, "name": "l"})),
		]

	def import_as_importer(self, members):
		path = self.archive(members)
		frappe.set_user(self.importer)
		course = import_course_zip(f"/private/files/{os.path.basename(path)}")["course"]
		frappe.set_user("Administrator")
		return course

	def test_a_public_and_a_private_asset_of_one_name_stay_two_files(self):
		name = f"figure-{self.hash}.png"
		self.import_as_importer(
			[
				*self.lesson_members(f"/files/{name}", f"/private/files/{name}"),
				(f"assets/files/{name}", ONE_PIXEL_PNG),
				(f"assets/private/files/{name}", ONE_PIXEL_PNG + b"private"),
			]
		)
		files = frappe.get_all("File", {"file_name": name}, ["file_url", "is_private"], order_by="is_private")
		self.assertEqual(
			[(file.file_url, file.is_private) for file in files],
			[(f"/files/{name}", 0), (f"/private/files/{name}", 1)],
		)
		private = frappe.get_doc("File", {"file_url": f"/private/files/{name}"})
		self.assertEqual(private.get_content(), ONE_PIXEL_PNG + b"private")

	def test_an_archive_cannot_expose_a_private_file_the_site_already_holds(self):
		victim, learner = self._user("Victim"), self._user("Learner")
		name, own = f"payslip-{self.hash}.png", f"diagram-{self.hash}.png"
		frappe.set_user(victim)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		held = frappe.get_doc(
			{"doctype": "File", "file_name": name, "content": ONE_PIXEL_PNG + b"held", "is_private": 1}
		).insert(ignore_permissions=True)
		self.addCleanup(lambda: os.path.exists(held.get_full_path()) and os.remove(held.get_full_path()))
		course = self.import_as_importer(
			[
				*self.lesson_members(held.file_url, f"/private/files/{own}"),
				(f"assets/private/files/{name}", ONE_PIXEL_PNG + b"mine"),
				(f"assets/private/files/{own}", ONE_PIXEL_PNG + b"own"),
			]
		)
		self.assertEqual(frappe.get_all("File", {"file_url": held.file_url}, pluck="owner"), [victim])
		self._create_enrollment(learner, course)
		frappe.set_user(learner)
		with self.assertRaises(frappe.PermissionError):
			serve_resource(held.file_url)
		# The archive's own private asset is the control: the course does serve its learner.
		with patch.object(course_lesson, "_serve_private_file", return_value="served"):
			self.assertEqual(serve_resource(f"/private/files/{own}"), "served")

	def test_an_asset_named_outside_the_archive_is_not_created(self):
		names = [f"{kind}-{self.hash}.png" for kind in ("climb", "root", "kept")]
		self.import_as_importer(
			[
				(f"assets/../../public/files/{names[0]}", ONE_PIXEL_PNG),
				(f"/assets/files/{names[1]}", ONE_PIXEL_PNG),
				(f"assets/files/{names[2]}", ONE_PIXEL_PNG),
			]
		)
		self.assertEqual(frappe.get_all("File", {"file_name": ("in", names)}, pluck="file_name"), [names[2]])

	def test_lessons_chapters_and_quizzes_that_share_a_title_all_arrive(self):
		def quiz(name):
			return {
				"doctype": "LMS Quiz",
				"name": f"{name}-{self.hash}",
				"title": f"Check {self.hash}",
				"passing_percentage": 50,
				"questions": [{"question": f"{name}-q", "question_detail": "Same?", "marks": 3}],
			}

		question = {
			"doctype": "LMS Question",
			"question": "Same?",
			"type": "Choices",
			"option_1": "Yes",
			"is_correct_1": 1,
			"option_2": "No",
		}
		members = []
		for name in ("a", "b"):
			block = {"type": "quiz", "data": {"quiz": f"{name}-{self.hash}"}}
			lesson = {
				"name": f"l{name}",
				"title": "Lesson",
				"chapter": f"c{name}",
				"content": json.dumps({"blocks": [block]}),
			}
			chapter = {"name": f"c{name}", "title": "Chapter", "lessons": [{"lesson": f"l{name}"}]}
			members += [
				(f"chapters/c{name}.json", json.dumps(chapter)),
				(f"lessons/l{name}.json", json.dumps(lesson)),
				(f"assessments/questions/{name}-q.json", json.dumps({**question, "name": f"{name}-q"})),
				(f"assessments/lms_quiz_{name}-{self.hash}.json", json.dumps(quiz(name))),
			]
		path = self.archive(members)
		frappe.set_user(self.importer)
		course = import_course_zip(f"/private/files/{os.path.basename(path)}")["course"]
		frappe.set_user("Administrator")

		chapters = frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter", order_by="idx")
		placed = [
			frappe.get_all("Lesson Reference", {"parent": chapter}, pluck="lesson") for chapter in chapters
		]
		self.assertEqual([len(lessons) for lessons in placed], [1, 1])
		quizzes = set()
		for (lesson,) in placed:
			content = json.loads(frappe.db.get_value("Course Lesson", lesson, "content"))
			quizzes.add(content["blocks"][0]["data"]["quiz"])
		self.assertEqual(len(quizzes), 2)
		for name in quizzes:
			rows = frappe.get_all("LMS Quiz Question", {"parent": name}, ["question", "marks"])
			self.assertEqual([row.marks for row in rows], [3])

	def test_an_import_cannot_add_test_cases_to_another_authors_exercise(self):
		exercise = self._create_programming_exercise(f"Victim {self.hash}").name
		cases = frappe.db.count("LMS Test Case", {"parent": exercise})
		test_case = {
			"doctype": "LMS Test Case",
			"parent": exercise,
			"parenttype": "LMS Programming Exercise",
			"parentfield": "test_cases",
			"input": "1 1",
			"expected_output": "999",
		}
		path = self.archive([(f"assessments/test_cases/tc-{self.hash}.json", json.dumps(test_case))])
		frappe.set_user(self.importer)
		import_course_zip(f"/private/files/{os.path.basename(path)}")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("LMS Test Case", {"parent": exercise}), cases)

	def test_people_from_another_site_match_by_email_and_an_ambiguous_one_is_refused(self):
		user = frappe.get_doc("User", self.instructor)
		self.assertEqual(get_local_user({"name": "elsewhere", "email": user.email.upper()}), user.name)
		with self.assertRaises(AmbiguousPersonError):
			get_local_user({"email": f"new-{self.hash}@example.com", "username": user.username})


class TestCourseExport(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.exporter = cls._user("Exporter", Role.INSTRUCTOR, Role.SYSTEM_MANAGER)
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.victim = cls._user("Victim")

	def setUp(self):
		super().setUp()
		self.course = self._course_with_lessons(self.exporter)
		self.hash = frappe.generate_hash(length=8).lower()

	def private_file(self, owner):
		frappe.set_user(owner)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		file = frappe.get_doc(
			{"doctype": "File", "file_name": f"secret-{self.hash}.txt", "is_private": 1, "content": b"secret"}
		).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		self.addCleanup(lambda: os.path.exists(file.get_full_path()) and os.remove(file.get_full_path()))
		return file.file_url

	def export(self, user):
		frappe.set_user(user)
		export_course_as_zip(self.course.name)
		frappe.set_user("Administrator")
		response = frappe.local.response
		path = frappe.get_site_path("private", "files", response.filename)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return zipfile.ZipFile(io.BytesIO(response.filecontent))

	def test_an_export_carries_only_the_courses_own_files(self):
		secret = self.private_file(self.victim)
		blocks = {"blocks": [{"type": "upload", "data": {"file_url": secret}}]}
		frappe.db.set_value("Course Lesson", self.course.lesson, "content", json.dumps(blocks))
		names = self.export(self.exporter).namelist()
		self.assertIn("course.json", names)
		self.assertNotIn(asset_member_path(secret), names)

	def test_a_path_in_the_courses_name_does_not_place_the_export(self):
		frappe.rename_doc("LMS Course", self.course.name, f"/tmp/{self.course.name}")
		frappe.set_user(self.exporter)
		with patch.object(exporter, "create_course_zip") as create:
			exporter.export_course_zip(f"/tmp/{self.course.name}")
		self.assertNotIn("/", create.call_args.args[0])

	def test_only_a_system_manager_exports(self):
		course = self._course_with_lessons(self.instructor).name
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			export_course_as_zip(course)

	def test_an_exported_course_imports_back(self):
		archive = self.export(self.exporter)
		path = frappe.get_site_path("private", "files", f"roundtrip-{self.hash}.zip")
		with open(path, "wb") as f, zipfile.ZipFile(f, "w") as copy:
			for name in archive.namelist():
				data = archive.read(name)
				if name == "course.json":
					course = json.loads(data)
					course["title"] = f"Round Trip {self.hash}"
					data = json.dumps(course)
				copy.writestr(name, data)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		frappe.set_user(self.exporter)
		course = import_course_zip(f"/private/files/{os.path.basename(path)}")["course"]
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("Course Lesson", {"course": course}), 1)
		self.assertIn(
			self.exporter, frappe.get_all("Course Instructor", {"parent": course}, pluck="instructor")
		)
