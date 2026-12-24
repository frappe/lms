"""Where a learner's AI conversation in a course is filed. Each attempt is LMS Lesson Evidence by
lesson, and what they know is kept on that same row: key ideas belong to one lesson with Lumi.
The tutor, the grader and the key idea checklist work from a Conversation or an idea record."""

from dataclasses import dataclass, field

import frappe
from frappe.model.document import Document

from lms.lms.ai import characters
from lms.lms.lessons.content import get_editorjs_blocks

LESSON_EVIDENCE = "LMS Lesson Evidence"

AI_KINDS = ("lumi", "roleplay", "scenario")


@dataclass
class Conversation:
	"""One learner's lesson with Lumi, or role-play."""

	evidence: str  # the LMS Lesson Evidence, which also keeps the key ideas
	course: str
	kind: str
	content: dict
	member: str
	status: str
	title: str
	key_ideas: list[dict] = field(default_factory=list)


def for_session(session: str, user: str | None = None, kind: str | None = None) -> Conversation | None:
	"""The conversation a Flow session belongs to, for `user` when given."""
	filters = {"flow_session": session}
	if user:
		filters["member"] = user
	name = frappe.db.get_value(LESSON_EVIDENCE, filters)
	if not name:
		return None
	found = _conversation(name)
	return found if not kind or found.kind == kind else None


def _conversation(name: str) -> Conversation:
	row = frappe.db.get_value(
		LESSON_EVIDENCE, name, ["course", "lesson", "kind", "member", "status"], as_dict=True
	)
	return Conversation(
		evidence=name,
		course=row.course,
		kind=row.kind,
		content=ai_block(row.lesson, row.kind),
		member=row.member,
		status=row.status,
		title=frappe.db.get_value("Course Lesson", row.lesson, "title"),
		key_ideas=lesson_key_ideas(row.lesson, row.course),
	)


# Idea records


def idea_record(name: str) -> tuple[Document, list]:
	"""The lesson evidence that keeps a learner's key ideas, and those ideas."""
	doc = frappe.get_doc(LESSON_EVIDENCE, name)
	return doc, lesson_key_ideas(doc.lesson, doc.course)


def situations_record(name: str) -> Document:
	"""The enrollment that keeps the learner's own situations, so every lesson builds on them."""
	return frappe.get_doc("LMS Enrollment", frappe.db.get_value(LESSON_EVIDENCE, name, "enrollment"))


# Course lessons


def ai_block(lesson: str, kind: str | None = None) -> dict:
	"""The data of the lesson's first AI block, or of its first block of `kind`."""
	return _find_block(_content(lesson), kind)[1]


def lesson_kind(lesson: str) -> str | None:
	return _find_block(_content(lesson))[0]


def is_finish(lesson: str) -> bool:
	"""Whether the lesson is the course's Finish: how it went, after every other lesson."""
	return _find_block(_content(lesson), "finish")[0] == "finish"


def _content(lesson: str) -> str | None:
	return frappe.db.get_value("Course Lesson", lesson, "content")


def _find_block(content: str | None, kind: str | None = None) -> tuple[str | None, dict]:
	for block in get_editorjs_blocks(content):
		if block.get("type") == kind or (not kind and block.get("type") in AI_KINDS):
			return block["type"], characters.name_cast(dict(block.get("data") or {}))
	return None, {}


def _key_ideas(points: list | None) -> list[dict]:
	return [
		{"idea": i, "heading": point.get("heading"), "body": point.get("body"), "source": point.get("source")}
		for i, point in enumerate(points or [])
	]


def lesson_key_ideas(lesson: str, course: str) -> list[dict]:
	"""The key ideas a lesson works on: its own Lumi points, or the course's first lesson with Lumi
	for a role-play, which practises what that lesson taught."""
	points = ai_block(lesson, "lumi").get("points")
	if points is None:
		return Outline(course).first_key_ideas()
	return _key_ideas(points)


def course_ai_lessons(course: str) -> list[tuple[str, str | None]]:
	"""Each lesson of the course in outline order, with the kind of its AI block or None."""
	return Outline(course).ai_lessons()


class Outline:
	"""A course's lessons in outline order with their content, read in three queries however many
	lessons there are. Pages that look at every lesson read the course through one of these."""

	def __init__(self, course: str) -> None:
		self.course = course
		chapters = frappe.get_all(
			"Chapter Reference", {"parent": course}, ["chapter", "idx"], order_by="idx asc"
		)
		chapter_number = {row.chapter: row.idx for row in chapters}
		references = frappe.get_all(
			"Lesson Reference",
			{"parent": ("in", list(chapter_number) or [""]), "parenttype": "Course Chapter"},
			["parent", "lesson", "idx"],
		)
		references.sort(key=lambda row: (chapter_number[row.parent], row.idx))
		lessons = {
			row.name: row
			for row in frappe.get_all(
				"Course Lesson",
				{"name": ("in", [row.lesson for row in references] or [""])},
				["name", "title", "content"],
			)
		}
		self.lessons = [
			frappe._dict(
				name=ref.lesson,
				title=lessons[ref.lesson].title,
				number=f"{chapter_number[ref.parent]}-{ref.idx}",
				chapter=ref.parent,
				content=lessons[ref.lesson].content,
			)
			for ref in references
			if ref.lesson in lessons
		]
		self._by_name = {lesson.name: lesson for lesson in self.lessons}

	def block(self, lesson: str, kind: str | None = None) -> tuple[str | None, dict]:
		"""The lesson's first AI block, or its first block of `kind`: its type and data."""
		return _find_block(self._by_name[lesson].content if lesson in self._by_name else None, kind)

	def kind(self, lesson: str) -> str | None:
		return self.block(lesson)[0]

	def finish(self) -> str | None:
		"""The course's Finish lesson."""
		return next((l.name for l in self.lessons if self.block(l.name, "finish")[0] == "finish"), None)

	def quiz(self, lesson: str) -> str | None:
		return self.block(lesson, "quiz")[1].get("quiz")

	def ai_lessons(self) -> list[tuple[str, str | None]]:
		return [(lesson.name, self.kind(lesson.name)) for lesson in self.lessons]

	def quizzes(self) -> list[str]:
		return [quiz for lesson in self.lessons if (quiz := self.quiz(lesson.name))]

	def first_key_ideas(self) -> list[dict]:
		"""The key ideas of the course's first lesson with Lumi."""
		first = next((name for name, kind in self.ai_lessons() if kind == "lumi"), None)
		return _key_ideas(self.block(first, "lumi")[1].get("points")) if first else []

	def key_ideas(self, lesson: str) -> list[dict]:
		points = self.block(lesson, "lumi")[1].get("points")
		return self.first_key_ideas() if points is None else _key_ideas(points)
