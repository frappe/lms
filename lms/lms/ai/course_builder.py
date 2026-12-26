"""The Course Builder: one Flow agent for every AI step of building a course.

Each step is a skill, a file in skills/, sent at the top of the step's own session. The agent's
prompt says only who it works for and how to use a skill, so it stays small, and a step reads
the instructions it needs and no other step's.
"""

import re
from pathlib import Path
from typing import TYPE_CHECKING

import frappe

from lms.lms.ai import setup
from lms.lms.ai.characters import cast_guide

if TYPE_CHECKING:
	from frappe.flow.doctype.flow_session.flow_session import FlowSession

SKILLS = Path(__file__).parent / "skills"
DRAFT_PLAN = "draft-plan"
SUGGEST_OUTCOMES = "suggest-outcomes"
ADD_KEY_IDEAS = "add-key-ideas"
WRITE_QUESTIONS = "write-questions"
FIND_MATERIAL = "find-material"

_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n+", re.DOTALL)
_SKILL_TAG = re.compile(r"<(/?skill)", re.IGNORECASE)

# Tool calls each step may make, as the model turns its own agent allowed before. One agent holds
# every step's tools, so the step's session says which of them it may call, and how often.
TOOL_CALLS = {DRAFT_PLAN: 30, SUGGEST_OUTCOMES: 4, ADD_KEY_IDEAS: 4, WRITE_QUESTIONS: 6, FIND_MATERIAL: 6}
STEP_KEY = "lms:builder-step:{session}"
CALLS_KEY = "lms:builder-calls:{session}"
STEP_SECONDS = 6 * 60 * 60


def open_session(title: str) -> "FlowSession":
	"""A new session with the Course Builder, for one step. Each step starts clean."""
	from frappe.flow.lib.session import new_session

	return new_session(setup.COURSE_BUILDER, title=title, approval_mode="Auto-approve")


def send(session: "FlowSession", skill_name: str, request: str) -> None:
	"""Start the step: its skill first, then what this course gives it. The step's tool saves what
	it makes. A skill tag inside the request, such as one written into uploaded material, is
	escaped, so only the skill at the top is one."""
	frappe.cache.set_value(
		STEP_KEY.format(session=session.name), {"skill": skill_name}, expires_in_sec=STEP_SECONDS
	)
	frappe.cache.delete_value(CALLS_KEY.format(session=session.name))
	request = _SKILL_TAG.sub(r"&lt;\1", request)
	session.chat(f'<skill name="{skill_name}">\n{skill(skill_name)}\n</skill>\n\n{request}')


def check_step(session: str, skill_name: str, counts: bool = True) -> None:
	"""Refuse a tool that belongs to another step, or one called more often than its step allows.
	`counts=False` for a step's final save, so searching cannot use up the tries a save needs."""
	key = STEP_KEY.format(session=session)
	step = frappe.cache.get_value(key)
	if not step:
		# A session of an old agent predates the Course Builder and keeps that agent's tools.
		# A Course Builder session with no step was not opened by send, or its record expired.
		if frappe.db.get_value("Flow Session", session, "agent") == setup.COURSE_BUILDER:
			frappe.throw(
				frappe._("This session has no step. Start the step again from the course."),
				frappe.PermissionError,
			)
		return
	if step["skill"] != skill_name:
		frappe.throw(
			frappe._("This step is {0}. Use only the tool its skill names.").format(step["skill"]),
			frappe.PermissionError,
		)
	if not counts:
		return
	if _count_call(session) > TOOL_CALLS[skill_name]:
		frappe.throw(frappe._("This step has used all its tries. Stop and reply with one short sentence."))


def _count_call(session: str) -> int:
	"""Atomic, so tool calls that overlap are each counted."""
	key = frappe.cache.make_key(CALLS_KEY.format(session=session))
	# nosemgrep: frappe-cache-breaks-multitenancy - make_key adds the site prefix; get_value/set_value cannot count atomically
	calls = frappe.cache.incr(key)
	frappe.cache.expire(key, STEP_SECONDS)
	return calls


def skill(name: str) -> str:
	"""A skill's instructions, without the name and description at its top."""
	text = _FRONTMATTER.sub("", (SKILLS / f"{name}.md").read_text(encoding="utf-8"), count=1)
	return text.replace("{{cast_guide}}", cast_guide().strip("\n")).strip()
