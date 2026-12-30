"""The questions a learner gets in an AI course's check: every key idea once, then the rest of the
slots on the ideas they found hard with Lumi.

A drafted check is an LMS Quiz holding the plan's whole question bank, each question tagged with
the key idea it tests, and limited to fewer questions than the bank holds. Other quizzes draw at
random in the browser. For a drafted one the server picks instead, once per attempt, from what the
learner's lesson with Lumi recorded, and the submission must answer from that pick."""

import json

import frappe
from frappe.utils import cint

from lms.lms.ai import ideas, learner

PICK_TTL = 7 * 24 * 60 * 60


def personal_questions(quiz: dict, member: str) -> list[str] | None:
	"""The question names this learner's attempt shows, or None when the quiz is not one to pick for:
	not drafted for an AI course, not limited, or the member not enrolled in that course."""
	course = quiz.get("drafted_for_course")
	limit = cint(quiz.get("limit_questions_to"))
	names = [row.get("question") for row in quiz.get("questions") or [] if row.get("question")]
	if not course or not limit or limit >= len(names):
		return None
	if not frappe.db.exists("LMS Enrollment", {"course": course, "member": member}):
		return None
	key = _key(quiz["name"], member)
	picked = frappe.cache.get_value(key)
	if picked and set(picked) <= set(names):
		return picked
	tags = dict(
		frappe.get_all(
			"LMS Question", filters={"name": ("in", names)}, fields=["name", "key_idea"], as_list=True
		)
	)
	bank = [{"idea": cint(tags.get(name))} for name in names]
	picked = [names[i] for i in ideas.pick(bank, _weak_ideas(course, member), limit)]
	frappe.cache.set_value(key, picked, expires_in_sec=PICK_TTL)
	return picked


def picked_for(quiz: str, member: str) -> list[str] | None:
	"""The pick this attempt was shown, if the quiz was picked for."""
	return frappe.cache.get_value(_key(quiz, member))


def forget(quiz: str) -> None:
	"""Drop every pick made for this quiz. Its questions changed, so an attempt someone opened
	earlier would otherwise be held to questions the quiz no longer has."""
	frappe.cache.delete_keys(f"lms:quiz-pick:{quiz}:")


def _key(quiz: str, member: str) -> str:
	# One pick per attempt: a new submission starts the next attempt with a fresh pick.
	attempt = frappe.db.count("LMS Quiz Submission", {"quiz": quiz, "member": member})
	return f"lms:quiz-pick:{quiz}:{member}:{attempt}"


def _weak_ideas(course: str, member: str) -> dict[int, int]:
	"""How much each key idea needs another look, from the course's lesson with Lumi."""
	lesson = next((name for name, kind in learner.course_ai_lessons(course) if kind == "lumi"), None)
	state = (
		frappe.db.get_value(learner.LESSON_EVIDENCE, {"lesson": lesson, "member": member}, "idea_state")
		if lesson
		else None
	)
	raw = json.loads(state or "{}")
	return {cint(idea): ideas.weakness(entry) for idea, entry in raw.items()}
