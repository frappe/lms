"""Fixtures for the SCORM tests: ZIPs, package records with their folders, and chapters."""

import hashlib
import io
import os
import shutil
import struct
import zipfile

import frappe
from frappe.client import get as client_get

from lms.lms.scorm import storage
from lms.tests.test_helpers import BaseTestUtils

MANIFEST_12 = (
	'<?xml version="1.0"?>'
	'<manifest xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">'
	'<resources><resource identifier="r1" adlcp:scormtype="sco" href="{href}"/></resources></manifest>'
)


def make_zip(entries, compression=zipfile.ZIP_DEFLATED) -> bytes:
	"""A ZIP of (name or ZipInfo, content) pairs."""
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
		for name, content in entries:
			archive.writestr(name, content)
	return buffer.getvalue()


def make_package_zip(href="index.html", extra=()) -> bytes:
	return make_zip([("imsmanifest.xml", MANIFEST_12.format(href=href)), (href, "<html>ok</html>"), *extra])


class ScormPackageMixin:
	"""Records with folders written straight to disk, removed after the test."""

	def _make_file(self, content: bytes, name="package.zip"):
		return frappe.get_doc(
			{"doctype": "File", "file_name": name, "is_private": 1, "content": content}
		).insert()

	def _make_package(self, course, files=None, launch_path="index.html", **fields):
		doc = frappe.get_doc(
			{
				"doctype": "LMS SCORM Package",
				"course": course,
				"status": "Ready",
				"launch_path": launch_path,
				**fields,
			}
		).insert()
		self.addCleanup(shutil.rmtree, storage.get_package_dir(doc.name), True)
		for relpath, body in (files or {}).items():
			self._write(doc.name, relpath, body)
		return doc

	def _write(self, package, relpath, body):
		path = os.path.join(storage.get_package_dir(package), relpath)
		os.makedirs(os.path.dirname(path), exist_ok=True)
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a test fixture path
		with open(path, "w") as f:
			f.write(body)

	def _scorm_chapter(self, course, title, package=None, idx=1):
		chapter = self._create_chapter(title, course)
		self._create_chapter_reference(course, chapter.name, idx=idx)
		lesson = self._create_lesson(f"{title} lesson", chapter.name, course)
		self._create_lesson_reference(chapter.name, lesson.name)
		frappe.db.set_value("Course Chapter", chapter.name, {"is_scorm_package": 1, "scorm": package})
		return frappe.get_doc("Course Chapter", chapter.name), lesson.name


RATIO_BOMB = b"\0" * (5 * 1024 * 1024)


def incompressible(size):
	"""Deterministic bytes that still defeat DEFLATE: a SHA-256 counter-mode stream."""
	blocks = (hashlib.sha256(i.to_bytes(8, "big")).digest() for i in range(size // 32 + 1))
	return b"".join(blocks)[:size]


def lie_about_size(path, member, declared):
	"""Rewrite the uncompressed size the last member's local and central headers claim."""
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a test fixture path
	with open(path, "rb") as f:
		data = bytearray(f.read())
	with zipfile.ZipFile(path) as zf:
		info = zf.getinfo(member)
	struct.pack_into("<I", data, info.header_offset + 22, declared)
	central = data.rfind(b"PK\x01\x02")
	struct.pack_into("<I", data, central + 24, declared)
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a test fixture path
	with open(path, "wb") as f:
		f.write(data)


# Asserted live in setUpClass rather than trusted. LMS Student is on every actor:
# add_lms_student_role is registered on User.before_insert and appends it
# unconditionally. The hash suffix is what keeps _create_user from reusing a stale User.
ACTOR_ROLES = {
	"outsider": {"All", "Desk User", "Guest", "LMS Student"},
	"learner": {"All", "Desk User", "Guest", "LMS Student"},
	"creator": {"All", "Desk User", "LMS Instructor", "Guest", "LMS Student"},
	"moderator": {"All", "Desk User", "Guest", "LMS Student", "Moderator"},
}

AUTHORING_ACTORS = ("creator", "moderator", "manager")

# The fields that name where a SCORM package lives on this site: its record, and the four
# the migration reads.
SCORM_FIELDS = ("scorm", "manifest_file", "launch_file", "scorm_package", "scorm_package_path")

LAUNCH_FILE = "/scorm/canary-course/canary-chapter/index.html"
MANIFEST_FILE = "/scorm/canary-course/canary-chapter/imsmanifest.xml"
PACKAGE_PATH = "/scorm/canary-course/canary-chapter"

ABSENT = "<absent>"


def drop_nulls(document):
	return {key: value for key, value in document.items() if value is not None}


class ScormChapterFixture(BaseTestUtils):
	"""One course with an intro chapter and a SCORM chapter after it, five actors. Shared
	by all three suites so the row the permlevel hides is the row the endpoint serves.
	Administrator is never an actor: it skips permlevels and agrees with anything."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# nosemgrep: frappe-setuser - acting as each fixture actor is the measurement
		frappe.set_user("Administrator")
		hash = frappe.generate_hash(length=6)
		cls.outsider = cls._create_user(f"csf-o-{hash}@example.com", "Ossie", "Outsider", [])
		cls.learner = cls._create_user(f"csf-l-{hash}@example.com", "Lena", "Learner", [])
		cls.creator = cls._create_user(f"csf-c-{hash}@example.com", "Cara", "Creator", ["LMS Instructor"])
		cls.moderator = cls._create_user(f"csf-m-{hash}@example.com", "Mo", "Moderator", ["Moderator"])
		cls.manager = cls._create_user(
			f"csf-a-{hash}@example.com", "Sam", "Manager", ["System Manager"], user_type="System User"
		)
		cls.course = cls._create_course(title=f"SCORM Field Scope {hash}", instructor=cls.creator.name)
		cls.chapter = cls._create_scorm_chapter(hash)
		cls._create_enrollment(cls.learner.name, cls.course.name)
		cls._assert_actor_roles()

	def tearDown(self):
		# nosemgrep: frappe-setuser - acting as each fixture actor is the measurement
		frappe.set_user("Administrator")
		super().tearDown()

	@classmethod
	def _create_scorm_chapter(cls, hash):
		"""All four SCORM fields, behind an ordinary chapter so the course can express a
		locked SCORM chapter. Save order is load-bearing: saving the in-hand chapter after
		_create_lesson_reference would delete the child row it just inserted."""
		intro = cls._create_chapter(f"Intro Chapter {hash}", cls.course.name)
		intro_lesson = cls._create_lesson(f"Intro Lesson {hash}", intro.name, cls.course.name)
		cls._create_lesson_reference(intro.name, intro_lesson.name)
		cls._create_chapter_reference(cls.course.name, intro.name, idx=1)

		chapter = cls._create_chapter(f"SCORM Chapter {hash}", cls.course.name)
		cls.package = cls._create_package_file(hash).name
		cls.scorm = cls._create_scorm_package()
		chapter.update(
			{
				"is_scorm_package": 1,
				"scorm": cls.scorm,
				"scorm_package": cls.package,
				"scorm_package_path": PACKAGE_PATH,
				"manifest_file": MANIFEST_FILE,
				"launch_file": LAUNCH_FILE,
			}
		)
		chapter.save()

		lesson = cls._create_lesson(f"SCORM Lesson {hash}", chapter.name, cls.course.name)
		cls._create_lesson_reference(chapter.name, lesson.name)
		cls._create_chapter_reference(cls.course.name, chapter.name, idx=2)
		cls.lesson = lesson
		return chapter

	@classmethod
	def _create_scorm_package(cls):
		"""A Ready package whose launch file is on disk, so playback has nothing to rebuild."""
		package = frappe.get_doc(
			{
				"doctype": "LMS SCORM Package",
				"course": cls.course.name,
				"package_file": cls.package,
				"status": "Ready",
				"launch_path": "index.html",
			}
		).insert()
		folder = storage.get_package_dir(package.name)
		os.makedirs(folder)
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - a test fixture path
		with open(os.path.join(folder, "index.html"), "w") as f:
			f.write("<p>canary</p>")
		cls.addClassCleanup(shutil.rmtree, folder, True)
		return package.name

	@classmethod
	def _create_package_file(cls, hash):
		"""`scorm_package` is a Link to File and save() validates every non-empty Link,
		so the fixture needs a File row that exists rather than a made-up name."""
		return frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"scorm-field-scope-{hash}.zip",
				"is_private": 1,
				"content": "not a real package; this suite never extracts one",
			}
		).insert()

	def _stored_scorm_values(self):
		"""What each SCORM field actually holds, with no permission layer applied. The
		controls weigh reads against this, not against "not absent": a fixture that stored
		nothing would answer None everywhere and pass a presence-only control."""
		return {
			"scorm": self.scorm,
			"manifest_file": MANIFEST_FILE,
			"launch_file": LAUNCH_FILE,
			"scorm_package_path": PACKAGE_PATH,
			"scorm_package": self.package,
		}

	@classmethod
	def _assert_actor_roles(cls):
		for label, expected in ACTOR_ROLES.items():
			roles = set(frappe.get_roles(getattr(cls, label).name))
			cls._require(
				roles == expected,
				f"{label}: holds {sorted(roles)}, not the roles this suite's expectations were derived against",
			)
		# Membership, not an exact set: frappe grants a desk account further roles that
		# differ by version, so an exact set would be a version assertion in disguise.
		# What matters is that this actor reaches the fields as an admin, not an author.
		manager_roles = set(frappe.get_roles(cls.manager.name))
		cls._require("System Manager" in manager_roles, "manager: lacks System Manager")
		cls._require("Moderator" not in manager_roles, "manager: holds Moderator")
		cls._require("LMS Instructor" not in manager_roles, "manager: holds LMS Instructor")

	def _single_doc_read(self, label):
		"""The REST single-doc path. `frappe.get_doc` runs no permission check at all,
		so the read has to go through the endpoint that applies field-level ones.
		Nulls are dropped as develop's `client.get` does; version-16 returns a withheld
		field as None instead."""
		# nosemgrep: frappe-setuser - acting as each fixture actor is the measurement
		frappe.set_user(getattr(self, label).name)
		try:
			return drop_nulls(client_get("Course Chapter", self.chapter.name))
		finally:
			# nosemgrep: frappe-setuser - acting as each fixture actor is the measurement
			frappe.set_user("Administrator")

	def _list_read(self, label):
		"""`frappe.get_list`, never `frappe.get_all` — get_all sets
		ignore_permissions=True and would bypass the rule under test."""
		# nosemgrep: frappe-setuser - acting as each fixture actor is the measurement
		frappe.set_user(getattr(self, label).name)
		try:
			rows = frappe.get_list(
				"Course Chapter",
				filters={"name": self.chapter.name},
				fields=["name", "title", "course", *SCORM_FIELDS],
			)
			return rows[0] if rows else None
		finally:
			# nosemgrep: frappe-setuser - acting as each fixture actor is the measurement
			frappe.set_user("Administrator")
