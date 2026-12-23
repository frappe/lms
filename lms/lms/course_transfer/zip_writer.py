"""Writing an export's ZIP file and handing it over."""

import os
import shutil
import tempfile
import zipfile
from typing import TYPE_CHECKING

import frappe
from frappe import _

from lms.lms.course_transfer.archive import (
	asset_member_path,
	get_file_md5,
	get_local_file_path,
	sanitize_string,
)

if TYPE_CHECKING:
	from lms.lms.doctype.course_chapter.course_chapter import CourseChapter
	from lms.lms.doctype.course_lesson.course_lesson import CourseLesson
	from lms.lms.doctype.lms_course.lms_course import LMSCourse


def create_course_zip(
	zip_filename: str,
	course: "LMSCourse",
	chapters: "list[CourseChapter]",
	lessons: "list[CourseLesson]",
	assets: list,
	assessments: list,
	questions: list,
	test_cases: list,
	instructors: list[frappe._dict],
	evaluator: dict | None,
	as_file: bool = False,
) -> str | None:
	try:
		tmp_path = os.path.join(tempfile.gettempdir(), zip_filename)
		build_course_zip(
			tmp_path,
			course,
			chapters,
			lessons,
			assets,
			assessments,
			questions,
			test_cases,
			instructors,
			evaluator,
		)
		final_path = move_zip_to_private(tmp_path, zip_filename)
		if as_file:
			try:
				return keep_export_as_file(zip_filename)
			except Exception:
				# No File row points at the ZIP, so nothing would ever delete it.
				delete_file(final_path)
				raise
		schedule_file_deletion(final_path, delay_seconds=600)  # 10 minutes
		serve_zip(final_path, zip_filename)
	except Exception:
		frappe.log_error(
			title="Course export failed", reference_doctype="LMS Course", reference_name=course.name
		)
		frappe.throw(
			_("Could not create the course ZIP file. Please try again later."),
			title=_("Course export failed"),
		)


def build_course_zip(
	tmp_path: str,
	course: "LMSCourse",
	chapters: "list[CourseChapter]",
	lessons: "list[CourseLesson]",
	assets: list,
	assessments: list,
	questions: list,
	test_cases: list,
	instructors: list[frappe._dict],
	evaluator: dict | None,
) -> None:
	with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zip_file:
		write_course_json(zip_file, course, evaluator)
		write_chapters_json(zip_file, chapters)
		write_lessons_json(zip_file, lessons)
		write_assessments_json(zip_file, assessments, questions, test_cases)
		write_assets(zip_file, assets)
		write_instructors_json(zip_file, instructors)
		write_evaluator_json(zip_file, evaluator)


def write_course_json(zip_file: zipfile.ZipFile, course: "LMSCourse", evaluator: dict | None = None) -> None:
	# `evaluator` keeps the archive format: importers read the Grader from it.
	course_json = {**course.as_dict(), "evaluator": evaluator and evaluator.get("name")}
	zip_file.writestr("course.json", frappe.as_json(course_json))


def write_chapters_json(zip_file: zipfile.ZipFile, chapters: "list[CourseChapter]") -> None:
	for chapter in chapters:
		chapter_data = chapter.as_dict()
		chapter_json = frappe.as_json(chapter_data)
		safe_name = sanitize_string(chapter.name)
		zip_file.writestr(f"chapters/{safe_name}.json", chapter_json)


def write_lessons_json(zip_file: zipfile.ZipFile, lessons: "list[CourseLesson]") -> None:
	for lesson in lessons:
		lesson_data = lesson.as_dict()
		lesson_json = frappe.as_json(lesson_data)
		safe_name = sanitize_string(lesson.name)
		zip_file.writestr(f"lessons/{safe_name}.json", lesson_json)


def write_assessments_json(
	zip_file: zipfile.ZipFile, assessments: list, questions: list, test_cases: list
) -> None:
	for question in questions:
		question_json = frappe.as_json(question)
		safe_name = sanitize_string(question["name"])
		zip_file.writestr(f"assessments/questions/{safe_name}.json", question_json)

	for test_case in test_cases:
		test_case_json = frappe.as_json(test_case)
		safe_name = sanitize_string(test_case["name"])
		zip_file.writestr(f"assessments/test_cases/{safe_name}.json", test_case_json)

	for assessment in assessments:
		assessment_json = frappe.as_json(assessment)
		doctype = "_".join(assessment["doctype"].lower().split(" "))
		safe_name = "_".join(sanitize_string(assessment["name"]).split(" "))
		zip_file.writestr(f"assessments/{doctype}_{safe_name}.json", assessment_json)


def write_assets(zip_file: zipfile.ZipFile, assets: list) -> None:
	for file_doc in assets:
		file_path = get_local_file_path(file_doc)
		if file_path:
			zip_file.write(file_path, asset_member_path(file_doc.file_url))


def keep_export_as_file(zip_filename: str) -> str | None:
	"""Keep the exported ZIP as a private File owned by the exporter, and return its file_url. It is
	attached to nothing: attached to the course, anyone who can read the course could open it."""
	file_path = frappe.get_site_path("private", "files", zip_filename)
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": zip_filename,
			"file_url": f"/private/files/{zip_filename}",
			"is_private": 1,
			"file_size": os.path.getsize(file_path),
			"content_hash": get_file_md5(file_path),
		}
	)
	# Without it version-16 re-reads the ZIP as text and keeps a corrupted copy instead.
	file_doc.flags.copy_from_existing_file = True
	file_doc.insert()
	return file_doc.file_url


def move_zip_to_private(tmp_path: str, zip_filename: str) -> str:
	final_path = os.path.join(frappe.get_site_path("private", "files"), zip_filename)
	shutil.move(tmp_path, final_path)
	return final_path


def write_instructors_json(zip_file: zipfile.ZipFile, instructors: list[frappe._dict]) -> None:
	instructors_json = frappe.as_json(instructors)
	zip_file.writestr("instructors.json", instructors_json)


def write_evaluator_json(zip_file: zipfile.ZipFile, evaluator: dict | None) -> None:
	if evaluator:
		zip_file.writestr("evaluator.json", frappe.as_json(evaluator))


def serve_zip(final_path: str, zip_filename: str) -> None:
	if not os.path.exists(final_path) or not os.path.isfile(final_path):
		frappe.throw(_("File not found"))

	safe_filename = sanitize_string(zip_filename)

	try:
		# nosemgrep: frappe-security-file-traversal - the ZIP this function just wrote, under a sanitized name
		with open(final_path, "rb") as f:
			frappe.local.response.filename = safe_filename
			frappe.local.response.filecontent = f.read()
			frappe.local.response.type = "download"
			frappe.local.response.content_type = "application/zip"
	except Exception as e:
		frappe.log_error(f"Error serving ZIP file: {str(e)}")
		frappe.throw(_("Error downloading file"))


def schedule_file_deletion(file_path: str, delay_seconds: int = 600) -> None:
	frappe.enqueue(
		delete_file,
		file_path=file_path,
		queue="long",
		timeout=delay_seconds,
		at_front=False,
		enqueue_after_commit=True,
	)


def delete_file(file_path: str) -> None:
	try:
		if os.path.exists(file_path):
			os.remove(file_path)
	except Exception as e:
		frappe.log_error(f"Error deleting exported file {file_path}: {e}")
