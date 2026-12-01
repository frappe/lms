"""Where a learner's AI conversation is filed, for skills and for courses alike.

A skill files each attempt as LMS Goal Evidence by step, and keeps what the learner knows on their
LMS Goal Assignment. A course built with AI files it as LMS Lesson Evidence by lesson, and keeps
what they know on that same row: key ideas belong to one lesson with Lumi. The tutor, the grader
and the key idea checklist work from a Conversation or an idea record, whichever filed it."""

import json
from dataclasses import dataclass, field

import frappe
from frappe.utils import cint

from lms.lms.ai import characters

GOAL_EVIDENCE = "LMS Goal Evidence"
LESSON_EVIDENCE = "LMS Lesson Evidence"

# A skill step's type, by the block kind a course lesson uses for it.
KINDS = {"Lesson": "lumi", "Role-play": "roleplay", "Scenario": "scenario", "Check": "check"}
AI_KINDS = ("lumi", "roleplay", "scenario")


@dataclass
class Conversation:
	"""One learner's Lumi lesson or role-play, wherever it is filed."""

	doctype: str  # the evidence doctype
	evidence: str
	record: str  # where key ideas are kept: the assignment, or the lesson evidence itself
	owner: str  # the skill or course whose material it teaches from
	kind: str
	content: dict
	member: str
	status: str
	title: str
	key_ideas: list[dict] = field(default_factory=list)

	@property
	def is_course(self) -> bool:
		return self.doctype == LESSON_EVIDENCE


def for_session(session: str, user: str | None = None, kind: str | None = None) -> Conversation | None:
	"""The conversation a Flow session belongs to, for `user` when given."""
	filters = {"flow_session": session}
	if user:
		filters["member"] = user
	if name := frappe.db.get_value(LESSON_EVIDENCE, filters):
		found = _course_conversation(name)
	elif name := frappe.db.get_value(GOAL_EVIDENCE, filters):
		found = _goal_conversation(name)
	else:
		return None
	return found if found and (not kind or found.kind == kind) else None


def _course_conversation(name: str) -> Conversation:
	row = frappe.db.get_value(
		LESSON_EVIDENCE, name, ["course", "lesson", "kind", "member", "status"], as_dict=True
	)
	return Conversation(
		doctype=LESSON_EVIDENCE,
		evidence=name,
		record=name,
		owner=row.course,
		kind=row.kind,
		content=ai_block(row.lesson, row.kind),
		member=row.member,
		status=row.status,
		title=frappe.db.get_value("Course Lesson", row.lesson, "title"),
		key_ideas=lesson_key_ideas(row.lesson, row.course),
	)


def _goal_conversation(name: str) -> Conversation | None:
	from lms.lms.ai import ideas

	row = frappe.db.get_value(
		GOAL_EVIDENCE,
		name,
		["goal", "assignment", "activity_index", "activity_type", "member", "status", "activity_title"],
		as_dict=True,
	)
	goal = frappe.get_doc("LMS Goal", row.goal)
	index = cint(row.activity_index)
	if not 0 <= index < len(goal.activities):
		return None
	activity = goal.activities[index]
	return Conversation(
		doctype=GOAL_EVIDENCE,
		evidence=name,
		record=row.assignment,
		owner=row.goal,
		kind=KINDS.get(activity.activity_type, ""),
		content=characters.name_cast(json.loads(activity.content or "{}")),
		member=row.member,
		status=row.status,
		title=row.activity_title,
		key_ideas=ideas.key_ideas(goal),
	)


# Idea records


def idea_record(name: str):
	"""The document that keeps a learner's key ideas, and those ideas: the lesson evidence of a
	course lesson with Lumi, or a skill's assignment."""
	from lms.lms.ai import ideas

	if frappe.db.exists(LESSON_EVIDENCE, name):
		doc = frappe.get_doc(LESSON_EVIDENCE, name)
		return doc, lesson_key_ideas(doc.lesson, doc.course)
	doc = frappe.get_doc("LMS Goal Assignment", name)
	return doc, ideas.key_ideas(frappe.get_doc("LMS Goal", doc.goal))


def situations_record(name: str):
	"""The document that keeps the learner's own situations: a course's enrollment, so every lesson
	builds on them, or a skill's assignment."""
	if frappe.db.exists(LESSON_EVIDENCE, name):
		return frappe.get_doc("LMS Enrollment", frappe.db.get_value(LESSON_EVIDENCE, name, "enrollment"))
	return frappe.get_doc("LMS Goal Assignment", name)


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
