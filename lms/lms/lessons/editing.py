"""Editing a course outline: add, move and delete its chapters and lessons."""

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from lms.lms.access.course import can_edit_course
from lms.lms.access.lesson import resolve_lesson_course
from lms.lms.doctype.course_lesson.course_lesson import refile_lesson_records
from lms.lms.scorm import package
from lms.lms.utils import require_existing


@frappe.whitelist(methods=["POST"])
def delete_lesson(lesson: str, chapter: str) -> None:
	"""Remove a lesson from its chapter and delete it, for the course's authors."""
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not can_edit_course(course):
		frappe.throw(_("You do not have permission to delete this lesson."), frappe.PermissionError)

	if not frappe.db.exists("Lesson Reference", {"parent": chapter, "lesson": lesson}):
		frappe.throw(_("This lesson is not in that chapter."))
	if frappe.db.get_value("LMS Course", course, "ai_status"):
		# A course built with AI keeps more than the lesson: its Finish, the quiz drafted for a
		# check and the course's minutes, all looked after where its plan removes a lesson.
		from lms.lms.ai.lesson_authoring import remove_lesson

		remove_lesson(lesson)
		return
	remove_lesson_from_chapter(lesson, chapter)


def remove_lesson_from_chapter(lesson: str, chapter: str) -> None:
	"""Take the lesson out of its chapter and delete it."""
	lessons = frappe.get_all(
		"Lesson Reference",
		{"parent": chapter},
		pluck="lesson",
		order_by="idx",
	)
	lessons.remove(lesson)
	frappe.db.delete("Lesson Reference", {"parent": chapter, "lesson": lesson})
	update_index(lessons, chapter)
	# Its discussions, progress and watch time go in CourseLesson.on_trash.
	frappe.delete_doc("Course Lesson", lesson)


@frappe.whitelist(methods=["POST"])
def create_lesson(chapter: str, title: str | None = None, content: str | dict | None = None) -> str:
	"""Append a lesson to the chapter, titled `title` or "Untitled lesson", atomically via add_lesson() (inserts the Course Lesson + its Lesson Reference in one request that rolls back together; returns the new docname).

	`content` is the lesson's Editor.js document, as JSON or a dict. It is saved through the
	lesson, so it is cleaned and its quizzes and assignments are checked as in the editor."""
	if not isinstance(chapter, str):
		frappe.throw(_("Chapter must be a string."))
	title = _clean_lesson_title(title)
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	# First, so a refusal does not tell a hidden chapter from a missing one.
	if not can_edit_course(course):
		frappe.throw(_("You do not have permission to add a lesson."), frappe.PermissionError)
	if not course:
		frappe.throw(_("Invalid chapter."))

	idx = frappe.db.count("Lesson Reference", {"parent": chapter}) + 1
	lesson = add_lesson(title or _("Untitled lesson"), chapter, course, idx)
	if content is not None:
		doc = frappe.get_doc("Course Lesson", lesson)
		doc.content = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
		doc.save()
	return lesson


def _clean_lesson_title(title: str | None) -> str | None:
	if title is None:
		return None
	if not isinstance(title, str):
		frappe.throw(_("Lesson title must be a string."))
	title = title.strip()
	if not title:
		frappe.throw(_("Lesson title cannot be empty."))
	max_length = _new_lesson_title_max_length()
	if len(title) > max_length:
		frappe.throw(_("Lesson title cannot be longer than {0} characters.").format(max_length))
	return title


def _new_lesson_title_max_length() -> int:
	"""Course Lesson autonames "{####} {title}" into a 140-character name column, so the
	title gets whatever the next number of the shared "" series leaves."""
	series = frappe.qb.DocType("Series")
	current = frappe.qb.from_(series).select(series.current).where(series.name == "").run()
	next_number = cint(current[0][0]) + 1 if current else 1
	return 140 - len(f"{next_number:04d} ")


@frappe.whitelist(methods=["POST"])
def update_lesson_index(lesson: str, sourceChapter: str, targetChapter: str, idx: int) -> None:
	"""Move `lesson` to 0-based position `idx` in `targetChapter`. The caller authors both courses."""
	source_course = frappe.db.get_value("Course Chapter", sourceChapter, "course")
	# The lesson's own course too: an outline row alone proves nothing about the lesson it names.
	if not (can_edit_course(source_course) and can_edit_course(resolve_lesson_course(lesson))):
		frappe.throw(_("You do not have permission to modify this lesson."), frappe.PermissionError)

	target_course = frappe.db.get_value("Course Chapter", targetChapter, "course")
	if not can_edit_course(target_course):
		frappe.throw(_("You do not have permission to modify this lesson."), frappe.PermissionError)
	if not target_course:
		frappe.throw(_("Chapter {0} does not exist.").format(targetChapter), frappe.DoesNotExistError)

	same_chapter = sourceChapter == targetChapter
	update_source_chapter(lesson, sourceChapter, idx, same_chapter)
	if same_chapter:
		return

	# The lesson's own chapter/course must follow it, or progress checks
	# that read Course Lesson directly keep using the old course.
	frappe.db.set_value("Course Lesson", lesson, {"chapter": targetChapter, "course": target_course})
	update_target_chapter(lesson, targetChapter, idx)
	refile_lesson_records(lesson, targetChapter, source_course, target_course)


def update_source_chapter(lesson: str, chapter: str, idx: int, hasMoved: bool = False) -> None:
	lessons = frappe.get_all(
		"Lesson Reference",
		{
			"parent": chapter,
		},
		pluck="lesson",
		order_by="idx",
	)

	if lesson not in lessons:
		frappe.throw(_("Lesson {0} is not in chapter {1}.").format(lesson, chapter), frappe.ValidationError)
	lessons.remove(lesson)
	if not hasMoved:
		frappe.db.delete("Lesson Reference", {"parent": chapter, "lesson": lesson})
	else:
		lessons.insert(idx, lesson)

	update_index(lessons, chapter)


def update_target_chapter(lesson: str, chapter: str, idx: int) -> None:
	lessons = frappe.get_all(
		"Lesson Reference",
		{
			"parent": chapter,
		},
		pluck="lesson",
		order_by="idx",
	)

	lessons.insert(idx, lesson)
	new_lesson_reference = frappe.new_doc("Lesson Reference")
	new_lesson_reference.update(
		{
			"lesson": lesson,
			"parent": chapter,
			"parenttype": "Course Chapter",
			"parentfield": "lessons",
		}
	)
	new_lesson_reference.insert()
	update_index(lessons, chapter)


def update_index(lessons: list, chapter: str) -> None:
	for row in lessons:
		frappe.db.set_value(
			"Lesson Reference", {"lesson": row, "parent": chapter}, "idx", lessons.index(row) + 1
		)


@frappe.whitelist(methods=["POST"])
def update_chapter_index(chapter: str, course: str, idx: int) -> None:
	"""Move `chapter` to 0-based position `idx` in the course outline, for the course's authors."""
	if not can_edit_course(course):
		frappe.throw(_("You do not have permission to modify this chapter."), frappe.PermissionError)

	chapters = frappe.get_all(
		"Chapter Reference",
		{"parent": course},
		pluck="chapter",
		order_by="idx",
	)

	if chapter not in chapters:
		frappe.throw(_("Chapter {0} is not in course {1}.").format(chapter, course), frappe.ValidationError)
	chapters.remove(chapter)
	chapters.insert(idx, chapter)

	for i, chapter_name in enumerate(chapters):
		frappe.db.set_value("Chapter Reference", {"chapter": chapter_name, "parent": course}, "idx", i + 1)


# Pinned to POST by .github/semgrep/security.yml's lms-mutating-whitelist-needs-post:
# validate_csrf_token returns early on GET.
@frappe.whitelist(methods=["POST"])
def upsert_chapter(
	title: str,
	course: str,
	is_scorm_package: bool = False,
	scorm_package: dict | None = None,
	name: str | None = None,
) -> Document:
	"""Create or rename a chapter, and give it the posted SCORM package; for the course's authors.
	A new package is extracted in the background, so the chapter shows Processing until then."""
	if not can_edit_course(course):
		frappe.throw(_("You do not have permission to modify this chapter."), frappe.PermissionError)

	chapter = get_editable_chapter(name, course) if name else frappe.new_doc("Course Chapter")
	chapter.update({"title": title, "course": course, "is_scorm_package": is_scorm_package})
	replaced = None
	if is_scorm_package:
		posted = frappe._dict(scorm_package or {}).get("name")
		scorm = package.attach(course, posted, current=chapter.get("scorm"))
		replaced = chapter.get("scorm") if scorm != chapter.get("scorm") else None
		chapter.scorm = scorm
	chapter.save()
	package.supersede(replaced, chapter.name, chapter.scorm)

	if not name:
		# Linked here so the Chapter Reference is saved with the chapter.
		course_doc = frappe.get_doc("LMS Course", course)
		course_doc.append("chapters", {"chapter": chapter.name})
		course_doc.save()

	if is_scorm_package and not len(chapter.lessons):
		add_lesson(title, chapter.name, course, 1)

	return chapter


def get_editable_chapter(name: str, course: str) -> Document:
	"""Chapter `name` of `course`, checked before anything is written."""
	chapter = frappe.get_doc("Course Chapter", name)
	if chapter.course != course:
		frappe.throw(_("A chapter cannot move to another course."), frappe.CannotChangeConstantError)
	chapter.check_permission("write")
	return chapter


def add_lesson(title: str, chapter: str, course: str, idx: int) -> str:
	lesson = frappe.new_doc("Course Lesson")
	lesson.update(
		{
			"title": title,
			"chapter": chapter,
			"course": course,
		}
	)
	lesson.insert()

	lesson_reference = frappe.new_doc("Lesson Reference")
	lesson_reference.update(
		{
			"lesson": lesson.name,
			"idx": idx,
			"parent": chapter,
			"parenttype": "Course Chapter",
			"parentfield": "lessons",
		}
	)
	lesson_reference.insert()

	return lesson.name


@frappe.whitelist(methods=["POST"])
def delete_chapter(chapter: str) -> None:
	"""Delete a chapter with its lessons and SCORM package, for the course's authors."""
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not can_edit_course(course):
		frappe.throw(_("You do not have permission to delete this chapter."), frappe.PermissionError)
	require_existing("Course Chapter", chapter)
	if frappe.db.get_value("LMS Course", course, "ai_status"):
		# The plan's lessons leave one at a time, so Finish stays and their quizzes go with them.
		from lms.lms.ai import course_plan, learner

		outline = learner.Outline(course)
		if any(course_plan.plan_kind(outline, row.name) for row in outline.lessons if row.chapter == chapter):
			frappe.throw(
				_("This chapter holds the lessons the plan made. Remove them one at a time instead."),
				title=_("Cannot Delete Chapter"),
			)
	frappe.delete_doc("Course Chapter", chapter)
