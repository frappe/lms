"""Exporting a course as a ZIP."""

import os
import secrets
import shutil
import tempfile
import zipfile

import frappe
from frappe import _

from lms.lms.course_archive import (
	asset_member_path,
	get_assessment_map,
	get_file_md5,
	get_local_file_path,
	sanitize_string,
)
from lms.lms.lesson_content import get_editorjs_blocks
from lms.lms.people import get_active_graders
from lms.lms.roles import Role


def export_course_zip(course_name, as_file=False):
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


def get_chapters_for_export(chapters: list):
	chapters_list = []
	for row in chapters:
		chapter = frappe.get_doc("Course Chapter", row.chapter)
		chapters_list.append(chapter)
	return chapters_list


def get_lessons_for_export(course_name: str):
	lessons = frappe.get_all("Course Lesson", {"course": course_name}, pluck="name")
	lessons_list = []
	for lesson in lessons:
		lesson_doc = frappe.get_doc("Course Lesson", lesson)
		lessons_list.append(lesson_doc)
	return lessons_list


def get_assessment_from_block(block):
	block_type = block.get("type")
	data_field = "exercise" if block_type == "program" else block_type
	name = block.get("data", {}).get(data_field)
	doctype = get_assessment_map().get(block_type)
	if frappe.db.exists(doctype, name):
		return frappe.get_doc(doctype, name)
	return None


def get_quiz_questions(doc):
	questions = []
	for q in doc.questions:
		question_doc = frappe.get_doc("LMS Question", q.question)
		questions.append(question_doc.as_dict())
	return questions


def get_exercise_test_cases(doc):
	test_cases = []
	for tc in doc.test_cases:
		test_case_doc = frappe.get_doc("LMS Test Case", tc.name)
		test_cases.append(test_case_doc.as_dict())
	return test_cases


def get_assessments_from_lesson(lesson):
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


def get_course_assessments(lessons):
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


def get_person(user):
	return frappe.db.get_value("User", user, PERSON_FIELDS, as_dict=True)


def get_course_instructors(course):
	people = (get_person(row.instructor) for row in course.instructors)
	return [person for person in people if person]


def get_course_evaluator(course):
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


def get_course_assets(course, lessons, instructors, evaluator):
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


def get_course_documents(course, lessons):
	documents = {("LMS Course", course.name)}
	documents.update(("Course Chapter", row.chapter) for row in course.chapters)
	documents.update(("Course Lesson", lesson.name) for lesson in lessons)
	return documents


def get_exportable_file(file_url, course_documents):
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


def create_course_zip(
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
	as_file=False,
):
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
	tmp_path, course, chapters, lessons, assets, assessments, questions, test_cases, instructors, evaluator
):
	with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zip_file:
		write_course_json(zip_file, course, evaluator)
		write_chapters_json(zip_file, chapters)
		write_lessons_json(zip_file, lessons)
		write_assessments_json(zip_file, assessments, questions, test_cases)
		write_assets(zip_file, assets)
		write_instructors_json(zip_file, instructors)
		write_evaluator_json(zip_file, evaluator)


def write_course_json(zip_file, course, evaluator=None):
	# `evaluator` keeps the archive format: importers read the Grader from it.
	course_json = {**course.as_dict(), "evaluator": evaluator and evaluator.get("name")}
	zip_file.writestr("course.json", frappe.as_json(course_json))


def write_chapters_json(zip_file, chapters):
	for chapter in chapters:
		chapter_data = chapter.as_dict()
		chapter_json = frappe.as_json(chapter_data)
		safe_name = sanitize_string(chapter.name)
		zip_file.writestr(f"chapters/{safe_name}.json", chapter_json)


def write_lessons_json(zip_file, lessons):
	for lesson in lessons:
		lesson_data = lesson.as_dict()
		lesson_json = frappe.as_json(lesson_data)
		safe_name = sanitize_string(lesson.name)
		zip_file.writestr(f"lessons/{safe_name}.json", lesson_json)


def write_assessments_json(zip_file, assessments, questions, test_cases):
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


def write_assets(zip_file, assets):
	for file_doc in assets:
		file_path = get_local_file_path(file_doc)
		if file_path:
			zip_file.write(file_path, asset_member_path(file_doc.file_url))


def keep_export_as_file(zip_filename):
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


def move_zip_to_private(tmp_path, zip_filename):
	final_path = os.path.join(frappe.get_site_path("private", "files"), zip_filename)
	shutil.move(tmp_path, final_path)
	return final_path


def write_instructors_json(zip_file, instructors):
	instructors_json = frappe.as_json(instructors)
	zip_file.writestr("instructors.json", instructors_json)


def write_evaluator_json(zip_file, evaluator):
	if evaluator:
		zip_file.writestr("evaluator.json", frappe.as_json(evaluator))


def serve_zip(final_path, zip_filename):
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


def schedule_file_deletion(file_path, delay_seconds=600):
	frappe.enqueue(
		delete_file,
		file_path=file_path,
		queue="long",
		timeout=delay_seconds,
		at_front=False,
		enqueue_after_commit=True,
	)


def delete_file(file_path):
	try:
		if os.path.exists(file_path):
			os.remove(file_path)
	except Exception as e:
		frappe.log_error(f"Error deleting exported file {file_path}: {e}")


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
