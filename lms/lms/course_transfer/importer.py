import os
import zipfile
from typing import TYPE_CHECKING, Any

import frappe
from frappe import _

from lms.lms.course_transfer.archive import (
	read_json_from_zip,
	validate_archive,
	validate_zip_file,
)
from lms.lms.course_transfer.import_assessments import create_assessment_docs, replace_assessment_names
from lms.lms.course_transfer.import_assets import create_assets
from lms.lms.course_transfer.import_people import map_people
from lms.lms.course_transfer.upload import get_uploaded_zip_path
from lms.lms.people import EDITOR, GRADER, can_grade
from lms.lms.pricing import PRICE_FIELDS
from lms.lms.roles import Role

if TYPE_CHECKING:
	from lms.lms.doctype.course_chapter.course_chapter import CourseChapter
	from lms.lms.doctype.lms_course.lms_course import LMSCourse


def import_course_zip(zip_file_path: str) -> dict[str, Any]:
	zip_file_path = zip_file_path.lstrip("/")
	actual_path = frappe.get_site_path(zip_file_path)
	validate_zip_file(actual_path)

	with zipfile.ZipFile(actual_path, "r") as zip_file:
		validate_archive(zip_file)
		course_data = read_json_from_zip(zip_file, "course.json")
		if not course_data:
			frappe.throw(_("Invalid course ZIP: Missing course.json"))

		create_assets(zip_file)
		local_users, skipped_people = map_people(zip_file)
		course_doc = create_course_doc(course_data, local_users)
		chapter_docs = create_chapter_docs(zip_file, course_doc.name)
		assessment_names = create_assessment_docs(zip_file)
		lesson_names = create_lesson_docs(zip_file, course_doc.name, chapter_docs, assessment_names)
		add_chapter_to_course(course_doc, chapter_docs)
		add_lessons_to_chapters(zip_file, chapter_docs, lesson_names)
		return {"course": course_doc.name, "skipped_people": skipped_people}


def get_course_fields() -> list[str]:
	return [
		"title",
		"tags",
		"image",
		"video_link",
		"card_gradient",
		"icon",
		"short_introduction",
		"description",
		"published",
		"upcoming",
		"featured",
		"disable_self_learning",
		"enforce_lesson_completion",
		"published_on",
		"category",
		"timezone",
		"paid_course",
		"paid_certificate",
		"course_price",
		"currency",
		"enable_country_prices",
		"enable_certification",
		"evaluation",
		"max_evaluations",
	]


def add_data_to_course(course_doc: "LMSCourse", course_data: dict[str, Any]) -> None:
	for field in get_course_fields():
		if field in course_data:
			course_doc.set(field, course_data[field])
	# An export from before evaluation was its own switch sold only evaluated certificates.
	if course_data.get("paid_certificate") and "evaluation" not in course_data:
		course_doc.update({"enable_certification": 1, "evaluation": 1})
	for row in course_data.get("prices") or []:
		course_doc.append("prices", {field: row.get(field) for field in PRICE_FIELDS})


def add_instructors_to_course(
	course_doc: "LMSCourse", course_data: dict[str, Any], local_users: dict[str, str]
) -> None:
	instructors = (local_users.get(row.get("instructor")) for row in course_data.get("instructors") or [])
	for instructor in dict.fromkeys(instructor for instructor in instructors if instructor):
		course_doc.append("instructors", {"instructor": instructor})


def verify_category(category_name: str | None) -> None:
	if category_name and not frappe.db.exists("LMS Category", category_name):
		category = frappe.new_doc("LMS Category")
		category.category = category_name
		# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
		category.insert(ignore_permissions=True)


def create_course_doc(course_data: dict[str, Any], local_users: dict[str, str]) -> "LMSCourse":
	course_doc = frappe.new_doc("LMS Course")
	add_instructors_to_course(course_doc, course_data, local_users)
	verify_category(course_data.get("category"))
	course_data.pop("instructors", None)
	course_data.pop("chapters", None)
	evaluator = course_data.pop("evaluator", None)
	grader = local_users.get(evaluator) if isinstance(evaluator, str) else None
	add_data_to_course(course_doc, course_data)
	if grader and can_grade(grader):
		editors = [{"member": row.instructor, "role": EDITOR} for row in course_doc.instructors]
		course_doc.set("people", [*editors, {"member": grader, "role": GRADER}])
	# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
	course_doc.insert(ignore_permissions=True)
	return course_doc


def exclude_meta_fields(data: dict[str, Any]) -> dict[str, Any]:
	meta_fields = ["name", "owner", "creation", "created_by", "modified", "modified_by", "docstatus"]
	return {k: v for k, v in data.items() if k not in meta_fields}


def create_chapter_docs(zip_file: zipfile.ZipFile, course_name: str) -> "dict[str, CourseChapter]":
	"""The new chapters, by the name each had on the source site: two may share a title."""
	chapter_docs = {}
	for file in zip_file.namelist():
		if file.startswith("chapters/") and file.endswith(".json"):
			chapter_data = read_json_from_zip(zip_file, file)
			source_name = chapter_data and chapter_data.get("name")
			chapter_data = exclude_meta_fields(chapter_data)
			if chapter_data:
				chapter_doc = frappe.new_doc("Course Chapter")
				chapter_data.pop("lessons", None)
				drop_scorm_fields(chapter_data)
				chapter_doc.update(chapter_data)
				chapter_doc.course = course_name
				# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
				chapter_doc.insert(ignore_permissions=True)
				chapter_docs[source_name] = chapter_doc
	return chapter_docs


def drop_scorm_fields(chapter_data: dict[str, Any]) -> None:
	"""The archive holds no SCORM package, only paths into the source site's, so an imported chapter arrives without one."""
	for field in (
		"is_scorm_package",
		"scorm",
		"scorm_package",
		"scorm_package_path",
		"manifest_file",
		"launch_file",
	):
		chapter_data.pop(field, None)


def create_lesson_docs(
	zip_file: zipfile.ZipFile,
	course_name: str,
	chapter_docs: "dict[str, CourseChapter]",
	assessment_names: dict[tuple[str, str], str],
) -> dict:
	"""Create the lessons and return each one's new name by the name it had on the source site."""
	lesson_names = {}
	for file in zip_file.namelist():
		if file.startswith("lessons/") and file.endswith(".json"):
			lesson_data = read_json_from_zip(zip_file, file)
			source_name = lesson_data and lesson_data.get("name")
			lesson_data = exclude_meta_fields(lesson_data)
			if lesson_data:
				lesson_doc = frappe.new_doc("Course Lesson")
				lesson_doc.update(lesson_data)
				lesson_doc.course = course_name
				chapter_doc = chapter_docs.get(lesson_data.get("chapter"))
				lesson_doc.chapter = chapter_doc.name if chapter_doc else None
				lesson_doc.content = (
					replace_assessment_names(lesson_doc.content, assessment_names)
					if lesson_doc.content
					else None
				)
				# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
				lesson_doc.insert(ignore_permissions=True)
				lesson_names[source_name] = lesson_doc.name
	return lesson_names


def add_lessons_to_chapters(
	zip_file: zipfile.ZipFile, chapter_docs: "dict[str, CourseChapter]", lesson_names: dict
) -> None:
	for file in zip_file.namelist():
		if file.startswith("chapters/") and file.endswith(".json"):
			chapter_data = read_json_from_zip(zip_file, file)
			chapter_doc = chapter_docs.get(chapter_data.get("name"))
			if not chapter_doc:
				continue
			for lesson in chapter_data.get("lessons", []):
				if lesson_name := lesson_names.get(lesson["lesson"]):
					chapter_doc.append("lessons", {"lesson": lesson_name})
			# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
			chapter_doc.save(ignore_permissions=True)


def add_chapter_to_course(course_doc: "LMSCourse", chapter_docs: "dict[str, CourseChapter]") -> None:
	course_doc.reload()
	for chapter_doc in chapter_docs.values():
		course_doc.append("chapters", {"chapter": chapter_doc.name})
	# nosemgrep: lms-unjustified-ignore-permissions - only System Managers import courses
	course_doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def import_course_from_zip(zip_file_path: str) -> dict:
	"""`zip_file_path` is the file_url of a ZIP the caller uploaded, or may otherwise read.

	Returns the new course and the people it could not map to a user here."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	zip_path = get_uploaded_zip_path(zip_file_path)
	return import_course_zip(os.path.relpath(zip_path, frappe.get_site_path()))
