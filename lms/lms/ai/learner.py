"""Where a learner's AI conversation in a course is filed. Each attempt is LMS Lesson Evidence by
lesson, and what they know is kept on that same row: key ideas belong to one lesson with Lumi.
The tutor, the grader and the key idea checklist work from a Conversation or an idea record."""

from dataclasses import dataclass, field

import frappe

from lms.lms.ai import characters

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


def idea_record(name: str):
	"""The lesson evidence that keeps a learner's key ideas, and those ideas."""
	doc = frappe.get_doc(LESSON_EVIDENCE, name)
	return doc, lesson_key_ideas(doc.lesson, doc.course)


def situations_record(name: str):
	"""The enrollment that keeps the learner's own situations, so every lesson builds on them."""
	return frappe.get_doc("LMS Enrollment", frappe.db.get_value(LESSON_EVIDENCE, name, "enrollment"))


# Course lessons


def ai_block(lesson: str, kind: str | None = None) -> dict:
	"""The data of the lesson's first AI block, or of its first block of `kind`."""
	return _ai_block(lesson, kind)[1]


def lesson_kind(lesson: str) -> str | None:
	return _ai_block(lesson)[0]


def _ai_block(lesson: str, kind: str | None = None) -> tuple[str | None, dict]:
	from lms.lms.utils import get_editorjs_blocks

	content = frappe.db.get_value("Course Lesson", lesson, "content")
	for block in get_editorjs_blocks(content):
		if block.get("type") == kind or (not kind and block.get("type") in AI_KINDS):
			return block["type"], characters.name_cast(dict(block.get("data") or {}))
	return None, {}


def lesson_key_ideas(lesson: str, course: str) -> list[dict]:
	"""The key ideas a lesson works on: its own Lumi points, or the course's first lesson with Lumi
	for a role-play, which practises what that lesson taught."""
	points = ai_block(lesson, "lumi").get("points")
	if points is None:
		first = next((name for name, kind in course_ai_lessons(course) if kind == "lumi"), None)
		points = ai_block(first, "lumi").get("points") if first else []
	return [
		{"idea": i, "heading": point.get("heading"), "body": point.get("body")}
		for i, point in enumerate(points or [])
	]


def course_ai_lessons(course: str) -> list[tuple[str, str | None]]:
	"""Each lesson of the course in outline order, with the kind of its AI block or None."""
	from lms.lms.utils import get_lessons

	return [(lesson.name, lesson_kind(lesson.name)) for lesson in get_lessons(course)]
