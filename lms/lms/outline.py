"""Editing a course outline: add, move and delete its chapters and lessons."""

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from lms.lms.access.course import can_author_course
from lms.lms.doctype.course_lesson.course_lesson import refile_lesson_records
from lms.lms.scorm_package import (
	_scorm_url,
	_stored_scorm_values,
	extract_package,
	get_launch_file,
	get_manifest_file,
)
from lms.lms.utils import require_existing


@frappe.whitelist(methods=["POST"])
def delete_lesson(lesson: str, chapter: str) -> None:
	"""Remove a lesson from its chapter and delete it, for the course's authors."""
	course = frappe.db.get_value("Course Chapter", chapter, "course")
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this lesson."), frappe.PermissionError)

	lessons = frappe.get_all(
		"Lesson Reference",
		{"parent": chapter},
		pluck="lesson",
		order_by="idx",
	)
	if lesson not in lessons:
		frappe.throw(_("This lesson is not in that chapter."))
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
	if not course:
		frappe.throw(_("Invalid chapter."))
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to add a lesson."), frappe.PermissionError)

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
	if not can_author_course(source_course):
		frappe.throw(_("You do not have permission to modify this lesson."), frappe.PermissionError)

	target_course = frappe.db.get_value("Course Chapter", targetChapter, "course")
	if not target_course:
		frappe.throw(_("Chapter {0} does not exist.").format(targetChapter), frappe.DoesNotExistError)
	if not can_author_course(target_course):
		frappe.throw(_("You do not have permission to modify this lesson."), frappe.PermissionError)

	same_chapter = sourceChapter == targetChapter
	update_source_chapter(lesson, sourceChapter, idx, same_chapter)
	if same_chapter:
		return

	update_target_chapter(lesson, targetChapter, idx)
	# The lesson's own chapter/course must follow it, or progress checks
	# that read Course Lesson directly keep using the old course.
	frappe.db.set_value("Course Lesson", lesson, {"chapter": targetChapter, "course": target_course})
	if source_course != target_course:
		refile_lesson_records(lesson, source_course, target_course)


def update_source_chapter(lesson: str, chapter: str, idx: int, hasMoved: bool = False):
	lessons = frappe.get_all(
		"Lesson Reference",
		{
			"parent": chapter,
		},
		pluck="lesson",
		order_by="idx",
	)

	lessons.remove(lesson)
	if not hasMoved:
		frappe.db.delete("Lesson Reference", {"parent": chapter, "lesson": lesson})
	else:
		lessons.insert(idx, lesson)

	update_index(lessons, chapter)


def update_target_chapter(lesson: str, chapter: str, idx: int):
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


def update_index(lessons: list, chapter: str):
	for row in lessons:
		frappe.db.set_value(
			"Lesson Reference", {"lesson": row, "parent": chapter}, "idx", lessons.index(row) + 1
		)


@frappe.whitelist(methods=["POST"])
def update_chapter_index(chapter: str, course: str, idx: int) -> None:
	"""Move `chapter` to 0-based position `idx` in the course outline, for the course's authors."""
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to modify this chapter."), frappe.PermissionError)

	chapters = frappe.get_all(
		"Chapter Reference",
		{"parent": course},
		pluck="chapter",
		order_by="idx",
	)

	if chapter in chapters:
		chapters.remove(chapter)

	chapters.insert(idx, chapter)

	for i, chapter_name in enumerate(chapters):
		frappe.db.set_value("Chapter Reference", {"chapter": chapter_name, "parent": course}, "idx", i + 1)


# Pinned to POST by .github/semgrep/security.yml's lms-mutating-whitelist-needs-post:
# validate_csrf_token returns early on GET, and the SCORM extraction's writes to disk
# outlive frappe's GET auto-rollback.
@frappe.whitelist(methods=["POST"])
def upsert_chapter(
	title: str,
	course: str,
	is_scorm_package: bool = False,
	scorm_package: dict | None = None,
	name: str | None = None,
) -> Document:
	"""Create or rename a chapter, extracting its SCORM package if it has one; for the course's authors."""
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to modify this chapter."), frappe.PermissionError)

	values = frappe._dict({"title": title, "course": course, "is_scorm_package": is_scorm_package})

	if name:
		chapter = get_editable_chapter(name, course)
	elif is_scorm_package:
		# extract_package keys the extraction dir off this chapter's own docname
		# (not its title, so two titles can't collide), which a fresh chapter needs
		# first; the whole request rolls back if extraction throws below.
		chapter = frappe.new_doc("Course Chapter")
		chapter.update(values)
		chapter.insert()
	else:
		chapter = None

	if is_scorm_package:
		values.update(get_scorm_values(course, chapter.name, name, scorm_package))

	if chapter is None:
		chapter = frappe.new_doc("Course Chapter")
	chapter.update(values)
	chapter.save()

	if not name:
		# Link the new chapter into the outline here (was client-side frappe.client.insert in ChapterModal.vue, which didn't reliably persist on CI); keeps the Chapter Reference atomic with the chapter.
		course_doc = frappe.get_doc("LMS Course", course)
		course_doc.append("chapters", {"chapter": chapter.name})
		course_doc.save()

	if is_scorm_package and not len(chapter.lessons):
		add_lesson(title, chapter.name, course, 1)

	return chapter


def get_editable_chapter(name: str, course: str) -> Document:
	"""Chapter `name` of `course`, checked before the SCORM extraction, whose files outlive a rollback."""
	chapter = frappe.get_doc("Course Chapter", name)
	if chapter.course != course:
		frappe.throw(_("A chapter cannot move to another course."), frappe.CannotChangeConstantError)
	chapter.check_permission("write")
	return chapter


def get_scorm_values(course: str, chapter: str, name: str | None, scorm_package: dict | None) -> dict:
	"""The chapter's SCORM fields after extracting the posted package, or its stored ones on a rename."""
	scorm_package = frappe._dict(scorm_package or {})
	if not scorm_package.get("name"):
		frappe.throw(_("Please attach a SCORM package before saving this chapter."))
	if not isinstance(scorm_package.name, str):
		frappe.throw(_("scorm_package name must be a string"))

	stored = _stored_scorm_values(name, scorm_package.name)
	if stored:
		# The File row was deleted out from under the chapter, but the package
		# was already extracted to disk. Re-extracting is impossible and is not
		# what a title edit asked for, so keep the extraction and let the save
		# through — otherwise the chapter can never be renamed again.
		#
		# scorm_package itself is cleared rather than rewritten: it is a Link to
		# File, and save() validates every non-empty Link unconditionally, so
		# putting the missing name back would just trade this error for a
		# LinkValidationError. The chapter stays playable off scorm_package_path.
		return {**stored, "scorm_package": None}

	if scorm_package.name != (name and frappe.db.get_value("Course Chapter", name, "scorm_package")):
		# Learners get the extracted files, so a new package must be a File the author may read.
		frappe.get_doc("File", scorm_package.name).check_permission("read")
	extract_path = extract_package(course, chapter, scorm_package)
	return {
		"scorm_package": scorm_package.name,
		"scorm_package_path": _scorm_url(extract_path),
		"manifest_file": _scorm_url(get_manifest_file(extract_path)),
		"launch_file": _scorm_url(get_launch_file(extract_path)),
	}


def add_lesson(title: str, chapter: str, course: str, idx: int):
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
	require_existing("Course Chapter", chapter)
	if not can_author_course(frappe.db.get_value("Course Chapter", chapter, "course")):
		frappe.throw(_("You do not have permission to delete this chapter."), frappe.PermissionError)
	frappe.delete_doc("Course Chapter", chapter)
