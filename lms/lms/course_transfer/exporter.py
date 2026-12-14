"""Exporting a course as a ZIP."""

import secrets
from typing import TYPE_CHECKING

import frappe
from frappe.model.document import Document

from lms.lms.course_transfer.archive import (
	get_assessment_map,
)
from lms.lms.course_transfer.zip_writer import create_course_zip
from lms.lms.lessons.content import get_editorjs_blocks
from lms.lms.people import get_active_graders
from lms.lms.roles import Role

if TYPE_CHECKING:
	from lms.lms.doctype.course_chapter.course_chapter import CourseChapter
	from lms.lms.doctype.course_lesson.course_lesson import CourseLesson
	from lms.lms.doctype.lms_course.lms_course import LMSCourse


def export_course_zip(course_name: str, as_file: bool = False) -> str | None:
	course = frappe.get_doc("LMS Course", course_name)
	chapters = get_chapters_for_export(course.chapters)
	lessons = get_lessons_for_export(course_name)
	instructors = get_course_instructors(course)
	evaluator = get_course_evaluator(course)
	assets = get_course_assets(course, lessons, instructors, evaluator)
	assessments, questions, test_cases = get_course_assessments(lessons)
	safe_time = frappe.utils.now_datetime().strftime("%Y%m%d_%H%M%S")
	zip_filename = f"{course.name}_{safe_time}_{secrets.token_hex(4)}.zip"
	return create_course_zip(
		zip_filename,
		course,
		chapters,
		lessons,
		assets,
		assessments,
		questions,
		test_cases,
		instructors,
		evaluator,
		as_file,
	)


def get_chapters_for_export(chapters: list) -> "list[CourseChapter]":
	chapters_list = []
	for row in chapters:
		chapter = frappe.get_doc("Course Chapter", row.chapter)
		chapters_list.append(chapter)
	return chapters_list


def get_lessons_for_export(course_name: str) -> "list[CourseLesson]":
	lessons = frappe.get_all("Course Lesson", {"course": course_name}, pluck="name")
	lessons_list = []
	for lesson in lessons:
		lesson_doc = frappe.get_doc("Course Lesson", lesson)
		lessons_list.append(lesson_doc)
	return lessons_list


def get_assessment_from_block(block: dict) -> Document | None:
	block_type = block.get("type")
	data_field = "exercise" if block_type == "program" else block_type
	name = block.get("data", {}).get(data_field)
	doctype = get_assessment_map().get(block_type)
	if frappe.db.exists(doctype, name):
		return frappe.get_doc(doctype, name)
	return None


def get_quiz_questions(doc: Document) -> list:
	questions = []
	for q in doc.questions:
		question_doc = frappe.get_doc("LMS Question", q.question)
		questions.append(question_doc.as_dict())
	return questions


def get_exercise_test_cases(doc: Document) -> list:
	test_cases = []
	for tc in doc.test_cases:
		test_case_doc = frappe.get_doc("LMS Test Case", tc.name)
		test_cases.append(test_case_doc.as_dict())
	return test_cases


def get_assessments_from_lesson(lesson: "CourseLesson") -> tuple[list, list, list]:
	assessments, questions, test_cases = [], [], []
	for block in get_editorjs_blocks(lesson.content):
		if block.get("type") not in ("quiz", "assignment", "program"):
			continue
		doc = get_assessment_from_block(block)
		if not doc:
			continue
		assessments.append(doc.as_dict())
		if doc.doctype == "LMS Quiz":
			questions.extend(get_quiz_questions(doc))
		elif doc.doctype == "LMS Programming Exercise":
			test_cases.extend(get_exercise_test_cases(doc))
	return assessments, questions, test_cases


def get_course_assessments(lessons: "list[CourseLesson]") -> tuple[list, list, list]:
	assessments, questions, test_cases = [], [], []
	for lesson in lessons:
		lesson_assessments, lesson_questions, lesson_test_cases = get_assessments_from_lesson(lesson)
		assessments.extend(lesson_assessments)
		questions.extend(lesson_questions)
		test_cases.extend(lesson_test_cases)
	return assessments, questions, test_cases


# Every field another site can match a person on, and what a new user is made from.
PERSON_FIELDS = [
	"name",
	"username",
	"email",
	"mobile_no",
	"phone",
	"first_name",
	"last_name",
	"full_name",
	"user_image",
]


def get_person(user: str) -> frappe._dict:
	return frappe.db.get_value("User", user, PERSON_FIELDS, as_dict=True)


def get_course_instructors(course: "LMSCourse") -> list[frappe._dict]:
	people = (get_person(row.instructor) for row in course.instructors)
	return [person for person in people if person]


def get_course_evaluator(course: "LMSCourse") -> frappe._dict | None:
	"""The first active Grader as a person, with the schedule fields an import copies."""
	grader = next(iter(get_active_graders(course.name)), None)
	if not grader or not frappe.db.exists("Evaluator Schedule", grader):
		return None
	evaluator = frappe.get_doc("Evaluator Schedule", grader)
	person = get_person(evaluator.evaluator)
	if person:
		person.update(
			unavailable_from=evaluator.unavailable_from,
			unavailable_to=evaluator.unavailable_to,
			schedule=[
				{"day": row.day, "start_time": row.start_time, "end_time": row.end_time}
				for row in evaluator.schedule
			],
		)
	return person


def get_course_assets(
	course: "LMSCourse",
	lessons: "list[CourseLesson]",
	instructors: list[frappe._dict],
	evaluator: dict | None,
) -> list:
	assets = []
	if course.image:
		assets.append(course.image)
	for lesson in lessons:
		for block in get_editorjs_blocks(lesson.content):
			if block.get("type") == "upload":
				url = block.get("data", {}).get("file_url")
				assets.append(url)
	for instructor in instructors:
		if instructor.get("user_image"):
			assets.append(instructor["user_image"])
	if evaluator:
		assets.append(evaluator.user_image)

	course_documents = get_course_documents(course, lessons)
	files = (
		get_exportable_file(url, course_documents) for url in set(assets) if url and isinstance(url, str)
	)
	return [file for file in files if file]


def get_course_documents(course: "LMSCourse", lessons: "list[CourseLesson]") -> set[tuple[str, str]]:
	documents = {("LMS Course", course.name)}
	documents.update(("Course Chapter", row.chapter) for row in course.chapters)
	documents.update(("Course Lesson", lesson.name) for lesson in lessons)
	return documents


def get_exportable_file(file_url: str, course_documents: set[tuple[str, str]]) -> Document | None:
	"""The earliest File row whose url matches file_url exactly (the column ignores case), if
	attached to the course, its chapters or lessons, or readable by the exporter. A later row
	naming the same url can be one the exporter made, so it never decides."""
	rows = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_folder": 0},
		fields=["name", "file_url"],
		order_by="creation asc",
	)
	original = next((row.name for row in rows if row.file_url == file_url), None)
	if not original:
		return None

	file_doc = frappe.get_doc("File", original)
	attached_to = (file_doc.attached_to_doctype, file_doc.attached_to_name)
	if attached_to in course_documents or frappe.has_permission("File", "read", doc=file_doc):
		return file_doc
	return None


@frappe.whitelist(methods=["POST"])
def export_course_as_zip(course_name: str) -> None:
	"""Download the course as a ZIP, for System Managers."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	export_course_zip(course_name)


# POST only: frappe rolls back a GET request, and the rollback deletes the new File and its ZIP.
@frappe.whitelist(methods=["POST"])
def export_course_as_file(course_name: str) -> str:
	"""Export the course as a ZIP kept as a private File, and return its file_url, for a caller that
	cannot take a download. The File is attached to nothing, so only the exporter can open it."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	return export_course_zip(course_name, as_file=True)
