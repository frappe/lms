"""Fixtures for the SCORM tests: ZIPs, package records with their folders, and chapters."""

import io
import os
import shutil
import zipfile

import frappe

from lms.lms.scorm import storage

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
