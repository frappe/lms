"""A course's chapters and lessons: outline, locking and progress."""

import frappe
from frappe import _
from frappe.utils import cint, flt

from lms.lms.doctype.lms_enrollment.lms_enrollment import update_enrollment
from lms.lms.lesson_content import get_editorjs_blocks
from lms.lms.locking import locked_get_all
from lms.lms.md import find_macros
from lms.lms.utils import get_lms_route, hides_own_enrollment


def get_chapters(course: str):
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


def get_lessons(course: str, chapter: dict = None, progress: bool = False):
	"""Returns lessons of a single chapter (when given) or all lessons of the course."""
	if chapter:
		return get_lesson_details(chapter, progress=progress)

	lessons = []
	for chapter in get_chapters(course):
		lessons += get_lesson_details(chapter, progress=progress)
	return lessons


def get_lesson_details(chapter: dict, progress: bool = False):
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
		lesson_details.icon = get_lesson_icon(lesson_details.body, lesson_details.content)

		if progress:
			lesson_details.is_complete = get_progress(lesson_details.course, lesson_details.name)

		lessons.append(lesson_details)
	return lessons


# The parts of an AI course's lessons, by their block type.
AI_LESSON_ICONS = {
	"lumi": "icon-lumi",
	"roleplay": "icon-roleplay",
	"scenario": "icon-scenario",
	"finish": "icon-finish",
}


def get_lesson_icon(body: str, content: str):
	from lms.lms.embeds import get_embed_config, is_tracked_video_block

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
				drafted = data.get("quiz") and frappe.db.get_value(
					"LMS Quiz", data["quiz"], "drafted_for_course"
				)
				return "icon-check" if drafted else "icon-quiz"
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


def get_lesson_url(course: str, lesson_number: str):
	if not lesson_number:
		return
	return get_lms_route(f"courses/{course}/learn/{lesson_number}")


def get_progress(course: str, lesson: str, member: str = None):
	if not member:
		member = frappe.session.user
	if hides_own_enrollment(course, member):
		return None

	return frappe.db.exists(
		"LMS Course Progress",
		{"course": course, "member": member, "lesson": lesson, "status": "Complete"},
		["status"],
	)


def get_course_progress(course: str, member: str = None, for_update: bool = False):
	"""Returns the course progress of the session user. Pass for_update when the result is
	written back, so the count sees lessons other requests completed meanwhile."""
	chapters = frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter")
	if not chapters:
		return 0
	lessons = frappe.get_all("Lesson Reference", {"parent": ("in", chapters)}, pluck="lesson")
	if not lessons:
		return 0
	member = member or frappe.session.user
	if for_update:
		completed_lessons = count_completed_lessons_locked(course, member, lessons)
	else:
		completed_lessons = frappe.db.count(
			"LMS Course Progress",
			{"course": course, "member": member, "status": "Complete", "lesson": ("in", lessons)},
		)
	precision = cint(frappe.db.get_default("float_precision")) or 3
	return flt(min(completed_lessons / len(lessons) * 100, 100), precision)


def count_completed_lessons_locked(course: str, member: str, lessons: list[str]) -> int:
	# Locked through the (member, course) index, so a recount locks only this
	# enrolment's rows: two learners in one course, or one learner in two courses,
	# lock disjoint ranges and cannot deadlock.
	rows = locked_get_all("LMS Course Progress", {"member": member, "course": course}, ["lesson", "status"])
	outline = set(lessons)
	return sum(1 for row in rows if row.lesson in outline and row.status == "Complete")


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
	packages = frappe.get_all(
		"LMS SCORM Package",
		filters={"name": ("in", [c.scorm for c in chapters if c.is_scorm_package and c.scorm])},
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


def get_completed_lessons(course: str, lesson_rows: list) -> set:
	if frappe.session.user == "Guest" or not lesson_rows or hides_own_enrollment(course):
		return set()
	return set(
		frappe.get_all(
			"LMS Course Progress",
			filters={
				"course": course,
				"member": frappe.session.user,
				"status": "Complete",
				"lesson": ("in", [lr.name for lr in lesson_rows]),
			},
			pluck="lesson",
		)
	)


def compute_locked_lessons(ordered_lesson_names: list, completed: set) -> set:
	"""Lesson names a student may not open yet, given the course order and what they finished.

	A lesson is open when it is at or before the first incomplete lesson, or when the
	student already completed it (so enabling the setting mid-cohort never revokes
	access to work already done).

	Names are deduped on first occurrence: a lesson reachable from two chapters would
	otherwise be locked by its later occurrence and, since the return value is a set of
	names, lock its earlier one too — with lesson one locked, even the redirect target
	is locked and the course is a dead end.
	"""
	locked = set()
	seen = set()
	past_first_incomplete = False
	for name in ordered_lesson_names:
		if name in seen:
			continue
		seen.add(name)
		if name in completed:
			continue
		if past_first_incomplete:
			locked.add(name)
		else:
			past_first_incomplete = True
	return locked


def get_ordered_lesson_rows(course: str) -> list:
	"""Lesson identity rows for a course, in (chapter idx, lesson idx) order.

	Deliberately narrow. The lock rule needs nothing but names and order, so this must
	not reuse get_outline_lessons: that selects body and content, the two largest text
	columns, and every gated lesson view would then transfer the whole course.

	The joins mirror get_outline_chapter / get_outline_lessons exactly (both reference
	tables inner-joined to their target doctype) so this list and the one build_outline
	derives its locks from can never diverge over a dangling reference row.
	"""
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	CourseChapter = frappe.qb.DocType("Course Chapter")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	CourseLesson = frappe.qb.DocType("Course Lesson")
	return (
		frappe.qb.from_(ChapterReference)
		.join(CourseChapter)
		.on(CourseChapter.name == ChapterReference.chapter)
		.join(LessonReference)
		.on(LessonReference.parent == CourseChapter.name)
		.join(CourseLesson)
		.on(CourseLesson.name == LessonReference.lesson)
		.select(
			CourseLesson.name.as_("name"),
			ChapterReference.chapter.as_("chapter_name"),
			ChapterReference.idx.as_("chapter_idx"),
			LessonReference.idx.as_("lesson_idx"),
		)
		.where(ChapterReference.parent == course)
		.orderby(ChapterReference.idx)
		.orderby(LessonReference.idx)
	).run(as_dict=True)


def build_outline(
	chapters: list,
	lesson_rows: list,
	files_by_name: dict,
	completed: set,
	progress: bool,
	enforce_completion: bool = False,
) -> list:
	# The outline is the course sidebar: titles, order and icons. Lesson content
	# (video, quiz, question) belongs to get_lesson, which checks who may open it.
	chapter_idx_by_name = {c.name: c.idx for c in chapters}
	lessons_by_chapter = {}
	for lr in lesson_rows:
		lesson = frappe._dict(
			name=lr.name,
			title=lr.title,
			include_in_preview=lr.include_in_preview,
			icon=get_lesson_icon(lr.body, lr.content),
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
	from lms.lms.access.lesson import get_lesson_gate

	_locked, resume = get_lesson_gate(course)
	if not resume:
		return {}

	return {
		"locked": 1,
		"not_found": 1,
		"title": _("Lesson not found"),
		"course_title": frappe.db.get_value("LMS Course", course, "title"),
		"redirect_to": get_lesson_index(resume),
	}


def get_video_details(lesson_name: str, course: str) -> list:
	if hides_own_enrollment(course):
		return []
	return frappe.get_all(
		"LMS Video Watch Duration",
		{"lesson": lesson_name, "member": frappe.session.user},
		["source", "watch_time"],
	)


def get_neighbour_lesson(course: str, chapter: int, lesson: int) -> dict:
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	LessonReference = frappe.qb.DocType("Lesson Reference")

	rows = (
		frappe.qb.from_(ChapterReference)
		.join(LessonReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.select(
			ChapterReference.idx.as_("chapter_idx"),
			LessonReference.idx.as_("lesson_idx"),
		)
		.where(ChapterReference.parent == course)
		.orderby(ChapterReference.idx)
		.orderby(LessonReference.idx)
	).run(as_dict=True)

	numbers = [f"{r.chapter_idx}.{r.lesson_idx}" for r in rows]
	current = f"{chapter}.{lesson}"
	try:
		index = numbers.index(current)
	except ValueError:
		return {"prev": None, "next": None}

	return {
		"prev": numbers[index - 1] if index > 0 else None,
		"next": numbers[index + 1] if index + 1 < len(numbers) else None,
	}


def recalculate_course_progress(course: str, member: str):
	# Locked before counting, so two completions for one enrollment recompute one after
	# the other and the second counts the first's lesson.
	membership = frappe.db.get_value(
		"LMS Enrollment",
		{
			"member": member,
			"course": course,
		},
		"name",
		for_update=True,
	)
	if not membership:
		from lms.lms.doctype.lms_program.lms_program import queue_progress_recount

		# No enrollment to write, but the member's programs still need rolling up.
		queue_progress_recount(member)
		return

	progress = get_course_progress(course, member, for_update=True)

	# A raw set_value here fired no doc events at all, so On Update webhooks and
	# DocType Event scripts never ran. update_enrollment() writes outside the version
	# guard but dispatches the save events; on_update rolls up program progress.
	update_enrollment(membership, {"progress": progress})
