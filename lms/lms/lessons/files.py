"""Which lessons show a private file, so serve_resource knows who may open it."""

from typing import NamedTuple

import frappe
from frappe.query_builder.functions import Locate

from lms.lms.access.course import courses_authored_by_each
from lms.lms.access.lesson import INSTRUCTOR_FIELDS
from lms.lms.roles import moderators_among

# Lesson content fields a student may reach vs. instructor-only fields (gated harder).
STUDENT_CONTENT_FIELDS = ("content", "body")


class _LessonReference(NamedTuple):
	"""One claim that `lesson` uses the bytes, plus the evidence behind the claim.

	`owner`/`canonical`/`untouched` describe the File row the claim came from; a claim
	found by searching lesson content carries the canonical row's owner instead.
	"""

	lesson: str
	instructor_only: bool
	attached: bool  # from a File row rather than a content match
	owner: str | None  # the File row's own owner
	canonical: bool  # that owner uploaded these bytes (the earliest File row for the url)
	untouched: bool  # the File row has not been edited since it was inserted


def _resolve_lesson_references(file_url: str) -> list[_LessonReference]:
	"""Every reference to file_url, tagged with the evidence it carries.

	Two sources, unioned:
	- File attachments (fast path). Gives the exact attached_to_field.
	- A search of the lesson content fields (the source of truth: uploaded files
	  are frequently private-but-unattached, and pre-existing/seeded files always are).
	An empty/unknown attachment field is treated as instructor-only (fail-closed).

	Nothing is judged here, and nothing is dropped: the rows anybody could have written
	are kept and tagged so that the whole set is weighed in one place, by
	_references_vouched_by_owner.
	"""
	file_rows = frappe.db.get_all(
		"File",
		filters={"file_url": file_url, "is_private": 1},
		fields=[
			"file_url",
			"owner",
			"creation",
			"modified",
			"attached_to_doctype",
			"attached_to_name",
			"attached_to_field",
		],
		order_by="creation asc, name asc",
	)
	# The database compares without case (and, per collation, accents); the file on disk
	# does not, so only a row naming exactly this url speaks for these bytes.
	file_rows = [r for r in file_rows if r.file_url == file_url]
	# The earliest row is the upload. Every later row only *names* the same url: frappe
	# hands a duplicate upload the existing file's url, and a File row naming any url at
	# all is cheap for any account to insert.
	canonical_owner = file_rows[0].owner if file_rows else None

	refs = [
		_LessonReference(
			lesson=r.attached_to_name,
			instructor_only=r.attached_to_field in INSTRUCTOR_FIELDS or not r.attached_to_field,
			attached=True,
			owner=r.owner,
			canonical=r.owner == canonical_owner,
			untouched=r.creation == r.modified,
		)
		for r in file_rows
		if r.attached_to_doctype == "Course Lesson" and r.attached_to_name
	]

	# Match the url as a literal substring via LOCATE (the query builder maps it to
	# STRPOS/INSTR per dialect) instead of a LIKE pattern: LIKE needs %/_ escaped, and
	# frappe.db.get_all(..., ["like", ...]) re-escapes the backslashes of an already
	# escaped pattern, so any file_url containing "_" or "%" (e.g.
	# Module_1_Introduction.pdf) silently matched nothing, denying enrolled students and
	# preview guests their own lesson media.
	lesson = frappe.qb.DocType("Course Lesson")
	fields = [(f, False) for f in STUDENT_CONTENT_FIELDS] + [(f, True) for f in INSTRUCTOR_FIELDS]
	for field, instructor_only in fields:
		rows = (
			frappe.qb.from_(lesson)
			.select(lesson.name, lesson[field])
			.where(Locate(file_url, lesson[field]) > 0)
			.run()
		)
		for name, value in rows:
			if file_url in value:
				refs.append(_LessonReference(name, instructor_only, False, canonical_owner, True, True))

	return refs


def _references_vouched_by_owner(references: list[_LessonReference]) -> list[tuple[str, bool]]:
	"""The references entitled to speak for the bytes.

	Everything a reference carries is attacker-writable except the identity of the
	canonical File row -- the earliest one, the upload of record. Any account may insert
	a File row naming another user's file_url, and any lesson's author may paste that url
	into their own lesson body. So a reference vouches only when:

	1. its owner uploaded the bytes and currently authors the lesson's course, or
	2. its owner uploaded the bytes and placed them on that lesson themselves: they own
	   the lesson, or their never-since-edited File row is attached to someone else's.
	   This is what keeps a course's media alive once its uploader stops authoring the
	   course, and covers the co-instructor who uploaded into a colleague's lesson.

	A row that did NOT upload the bytes is weighed only while its owner still holds
	blanket authority over every lesson -- a Moderator, who therefore satisfies (1) for
	every course -- and is refused once that ends. The site keeps no record of who could
	write which lesson when, and "a File row says so" is exactly the claim a forged row
	makes, so a former moderator's second row for someone else's upload loses its vouch:
	the deliberate fail-closed side. Guessing the other way would hand every Course
	Creator any private file whose url they can name.
	"""
	lessons = {ref.lesson for ref in references}
	rows = frappe.db.get_all(
		"Course Lesson",
		filters={"name": ("in", list(lessons))},
		fields=["name", "course", "owner"],
	)
	lesson_course = {row.name: row.course for row in rows}
	lesson_owner = {row.name: row.owner for row in rows}

	# Rows that only name the url. Kept solely for an owner with blanket lesson authority.
	borrowed = {ref.owner for ref in references if ref.attached and not ref.canonical}
	trusted = references
	if borrowed:
		moderators = moderators_among(borrowed)
		trusted = [ref for ref in references if ref.canonical or ref.owner in moderators]

	authored = courses_authored_by_each({ref.owner for ref in trusted}, lesson_course.values())

	vouched = []
	for ref in trusted:
		placed_by_uploader = ref.attached and ref.canonical and lesson_owner.get(ref.lesson) is not None
		if lesson_course.get(ref.lesson) in authored.get(ref.owner, ()):
			vouched.append((ref.lesson, ref.instructor_only))
		elif placed_by_uploader and (lesson_owner[ref.lesson] == ref.owner or ref.untouched):
			vouched.append((ref.lesson, ref.instructor_only))
	return vouched
