"""A course's chapters and lessons, as its outline shows them."""

from collections.abc import Iterable
from typing import NotRequired, TypedDict

import frappe
from frappe import _

from lms.lms.access.lesson import get_lesson_gate
from lms.lms.embeds import get_embed_config, is_tracked_video_block
from lms.lms.lessons.content import get_editorjs_blocks
from lms.lms.lessons.progress import compute_locked_lessons, get_progress
from lms.lms.md import find_macros
from lms.lms.utils import get_lms_route


class OutlineLesson(TypedDict):
	name: str
	title: str
	include_in_preview: int
	icon: str
	file_type: str | None
	course: str | None
	chapter: str
	number: str
	is_complete: NotRequired[bool]
	locked: NotRequired[int]


class ScormFile(TypedDict):
	name: str
	file_name: str | None
	file_size: int | None
	file_url: str | None


class OutlineChapter(TypedDict):
	name: str
	title: str
	is_scorm_package: int
	scorm_package: ScormFile | None
	idx: int
	lessons: list[OutlineLesson]
	scorm_status: NotRequired[str | None]
	scorm_error: NotRequired[str | None]


def get_chapters(course: str) -> list[frappe._dict]:
	"""Returns all chapters of this course."""
	if not course:
		return []
	chapters = frappe.get_all("Chapter Reference", {"parent": course}, ["idx", "chapter"], order_by="idx")
	for chapter in chapters:
		chapter_details = frappe.db.get_value(
			"Course Chapter",
			{"name": chapter.chapter},
			["name", "title"],
			as_dict=True,
		)
		chapter.update(chapter_details)
	return chapters


def get_lessons(course: str, chapter: dict = None, progress: bool = False) -> list[frappe._dict]:
	"""Returns lessons of a single chapter (when given) or all lessons of the course."""
	if chapter:
		return get_lesson_details(chapter, progress=progress)

	lessons = []
	for chapter in get_chapters(course):
		lessons += get_lesson_details(chapter, progress=progress)
	return lessons


def get_lesson_details(chapter: dict, progress: bool = False) -> list[frappe._dict]:
	lessons = []
	lesson_list = frappe.get_all(
		"Lesson Reference", {"parent": chapter.name}, ["lesson", "idx"], order_by="idx"
	)
	for row in lesson_list:
		lesson_details = frappe.db.get_value(
			"Course Lesson",
			row.lesson,
			[
				"name",
				"title",
				"include_in_preview",
				"body",
				"creation",
				"youtube",
				"quiz_id",
				"question",
				"file_type",
				"instructor_notes",
				"course",
				"chapter",
				"content",
			],
			as_dict=True,
		)
		lesson_details.number = f"{chapter.idx}-{row.idx}"
		if progress:
			lesson_details.is_complete = get_progress(lesson_details.course, lesson_details.name)
		lessons.append(lesson_details)

	drafted_quizzes = get_drafted_quizzes(lesson.content for lesson in lessons)
	for lesson in lessons:
		lesson.icon = get_lesson_icon(lesson.body, lesson.content, drafted_quizzes)
	return lessons


# The parts of an AI course's lessons, by their block type.
AI_LESSON_ICONS = {
	"lumi": "icon-lumi",
	"roleplay": "icon-roleplay",
	"scenario": "icon-scenario",
	"finish": "icon-finish",
}


def get_drafted_quizzes(contents: Iterable[str | None]) -> set[str]:
	"""The quizzes placed in `contents` that were drafted with an AI course."""
	quizzes = {
		block["data"]["quiz"]
		for content in contents
		for block in get_editorjs_blocks(content)
		if block.get("type") == "quiz" and (block.get("data") or {}).get("quiz")
	}
	if not quizzes:
		return set()
	filters = {"name": ["in", list(quizzes)], "drafted_for_course": ["is", "set"]}
	return set(frappe.get_all("LMS Quiz", filters=filters, pluck="name"))


def get_lesson_icon(body: str, content: str, drafted_quizzes: set[str] | None = None) -> str:
	"""`drafted_quizzes` is get_drafted_quizzes of the lessons being listed; read when not given."""
	if content:
		config = get_embed_config()
		for block in get_editorjs_blocks(content):
			data = block.get("data") or {}
			if block.get("type") == "upload" and (data.get("file_type") or "").lower() in [
				"mp4",
				"webm",
				"ogg",
				"mov",
			]:
				return "icon-youtube"

			if is_tracked_video_block(block, config):
				return "icon-youtube"

			if block.get("type") == "quiz":
				# An AI course's check is a quiz drafted with the course.
				if drafted_quizzes is None:
					drafted_quizzes = get_drafted_quizzes([content])
				return "icon-check" if data.get("quiz") in drafted_quizzes else "icon-quiz"
			if block.get("type") in AI_LESSON_ICONS:
				return AI_LESSON_ICONS[block["type"]]
			if block.get("type") == "assignment":
				return "icon-assignment"
			if block.get("type") == "program":
				return "icon-code"

		return "icon-list"

	macros = find_macros(body)
	for macro in macros:
		if macro[0] == "YouTubeVideo" or macro[0] == "Video":
			return "icon-youtube"
		elif macro[0] == "Quiz":
			return "icon-quiz"

	return "icon-list"


def get_lesson_index(lesson_name: str) -> str:
	"""Returns the {chapter_index}.{lesson_index} for the lesson."""
	lesson = frappe.db.get_value("Lesson Reference", {"lesson": lesson_name}, ["idx", "parent"], as_dict=True)
	if not lesson:
		return "1-1"

	chapter = frappe.db.get_value("Chapter Reference", {"chapter": lesson.parent}, ["idx"], as_dict=True)
	if not chapter:
		return "1-1"

	return f"{chapter.idx}-{lesson.idx}"


def get_lesson_url(course: str, lesson_number: str) -> str | None:
	if not lesson_number:
		return
	return get_lms_route(f"courses/{course}/learn/{lesson_number}")


def get_lesson_count(course: str) -> int:
	chapter_references = frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter")
	if not chapter_references:
		return 0
	return frappe.db.count("Lesson Reference", {"parent": ("in", chapter_references)})


def update_lesson_count(course: str | None) -> None:
	"""Store the course's lesson count, which its card shows."""
	if course:
		frappe.db.set_value("LMS Course", course, "lessons", get_lesson_count(course))


def get_outline_chapter(course: str) -> list:
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	CourseChapter = frappe.qb.DocType("Course Chapter")
	return (
		frappe.qb.from_(ChapterReference)
		.join(CourseChapter)
		.on(CourseChapter.name == ChapterReference.chapter)
		.select(
			ChapterReference.idx.as_("idx"),
			CourseChapter.name.as_("name"),
			CourseChapter.title.as_("title"),
			CourseChapter.is_scorm_package.as_("is_scorm_package"),
			CourseChapter.scorm.as_("scorm"),
		)
		.where(ChapterReference.parent == course)
		.orderby(ChapterReference.idx)
	).run(as_dict=True)


def get_outline_lessons(chapter_names: list) -> list:
	LessonReference = frappe.qb.DocType("Lesson Reference")
	CourseLesson = frappe.qb.DocType("Course Lesson")
	return (
		frappe.qb.from_(LessonReference)
		.join(CourseLesson)
		.on(CourseLesson.name == LessonReference.lesson)
		.select(
			LessonReference.parent.as_("chapter_name"),
			LessonReference.idx.as_("lesson_idx"),
			CourseLesson.name.as_("name"),
			CourseLesson.title.as_("title"),
			CourseLesson.include_in_preview.as_("include_in_preview"),
			CourseLesson.body.as_("body"),
			CourseLesson.content.as_("content"),
			CourseLesson.file_type.as_("file_type"),
			CourseLesson.course.as_("course"),
			CourseLesson.chapter.as_("chapter"),
		)
		.where(LessonReference.parent.isin(chapter_names))
		.orderby(LessonReference.idx)
	).run(as_dict=True)


def get_scorm_files(chapters: list) -> dict:
	"""Each linked SCORM package's ZIP File, status and error, by package."""
	package_names = [c.scorm for c in chapters if c.is_scorm_package and c.scorm]
	if not package_names:
		return {}
	packages = frappe.get_all(
		"LMS SCORM Package",
		filters={"name": ("in", package_names)},
		fields=["name", "package_file", "status", "error"],
	)
	file_names = [p.package_file for p in packages if p.package_file]
	files = frappe.get_all(
		"File",
		filters={"name": ("in", file_names or [""])},
		fields=["name", "file_name", "file_size", "file_url"],
	)
	files_by_name = {f.name: f for f in files}
	return {p.name: frappe._dict(p, file=files_by_name.get(p.package_file)) for p in packages}


def build_outline(
	chapters: list,
	lesson_rows: list,
	files_by_name: dict,
	completed: set,
	progress: bool,
	enforce_completion: bool = False,
) -> list[OutlineChapter]:
	# The outline is the course sidebar: titles, order and icons. Lesson content
	# (video, quiz, question) belongs to get_lesson, which checks who may open it.
	chapter_idx_by_name = {c.name: c.idx for c in chapters}
	drafted_quizzes = get_drafted_quizzes(lr.content for lr in lesson_rows)
	lessons_by_chapter = {}
	for lr in lesson_rows:
		lesson = frappe._dict(
			name=lr.name,
			title=lr.title,
			include_in_preview=lr.include_in_preview,
			icon=get_lesson_icon(lr.body, lr.content, drafted_quizzes),
			file_type=lr.file_type,
			course=lr.course,
			chapter=lr.chapter,
			number=f"{chapter_idx_by_name[lr.chapter_name]}-{lr.lesson_idx}",
		)
		if progress:
			lesson.is_complete = lr.name in completed
		lessons_by_chapter.setdefault(lr.chapter_name, []).append(lesson)

	if progress and enforce_completion:
		ordered_names = [lesson.name for c in chapters for lesson in lessons_by_chapter.get(c.name, [])]
		locked = compute_locked_lessons(ordered_names, completed)
		for lessons in lessons_by_chapter.values():
			for lesson in lessons:
				lesson.locked = 1 if lesson.name in locked else 0

	outline = []
	for c in chapters:
		lessons = lessons_by_chapter.get(c.name, [])
		chapter = frappe._dict(
			name=c.name,
			title=c.title,
			is_scorm_package=c.is_scorm_package,
			scorm_package=None,
			idx=c.idx,
			lessons=lessons,
		)
		# Only for the course's authors: get_course_outline clears `scorm` for everyone else.
		if package := files_by_name.get(c.scorm):
			chapter.update(scorm_package=package.file, scorm_status=package.status, scorm_error=package.error)
		outline.append(chapter)
	return outline


def gate_redirect(course: str) -> dict:
	"""The locked payload for a lesson number that resolves to nothing.

	Typing a lesson number that does not exist is the same URL tampering the gate is
	there to catch, so on a gated course it lands the student back on their current
	lesson rather than on the course page. Off a gated course the caller keeps the
	existing empty response.

	`not_found` travels with `locked` so the page can say which of the two happened:
	the lesson does not exist, and telling the student to finish the earlier lessons to
	unlock it would be a lie.
	"""
	_locked, resume = get_lesson_gate(course)
	if not resume:
		return {}

	return {
		"locked": 1,
		"not_found": 1,
		"title": _("Lesson not found"),
		"course_title": frappe.get_cached_value("LMS Course", course, "title"),
		"redirect_to": get_lesson_index(resume),
	}
