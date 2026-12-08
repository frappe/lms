"""Key ideas: what each learner has shown they understand in a lesson with Lumi, and where they
struggled.

The key ideas are the points of the lesson's Lumi block, numbered from 0. Lumi confirms each one
during teaching, moments record misses against them, and quiz questions are tagged with the idea
they test. A learner's weak ideas get the extra questions in the course's quiz.
"""

import json
import random

import frappe
from frappe import _
from frappe.utils import cint


def progress(evidence) -> dict[int, dict]:
	"""Per idea: confirmed, taught (Lumi had to teach it), misses and confident misses in moments."""
	raw = json.loads(evidence.idea_state or "{}")
	return {cint(key): value for key, value in raw.items()}


def confirm(evidence_name: str, idea: int, needed_teaching: bool) -> list[int]:
	"""Mark an idea as understood. Returns the ideas still to confirm."""
	evidence, all_ideas = _record(evidence_name)
	ideas = [i["idea"] for i in all_ideas]
	if idea not in ideas:
		frappe.throw(_("There is no key idea {0}.").format(idea), title=_("Unknown Key Idea"))
	_update(evidence, idea, confirmed=True, taught=needed_teaching)
	# The lesson's page knows its lesson, not the evidence row that keeps its ideas.
	frappe.publish_realtime("lms_lesson_ideas", {"lesson": evidence.lesson}, user=evidence.member)
	return [i for i in ideas if not progress(evidence).get(i, {}).get("confirmed")]


def unconfirmed(evidence_name: str) -> list[dict]:
	evidence, all_ideas = _record(evidence_name)
	state = progress(evidence)
	return [idea for idea in all_ideas if not state.get(idea["idea"], {}).get("confirmed")]


def record_moment(evidence_name: str, idea: int | None, correct: bool, confidence: str | None) -> None:
	"""Count a missed moment against its idea; a confident miss counts as a misconception."""
	if idea is None or correct:
		return
	evidence, all_ideas = _record(evidence_name)
	if not 0 <= cint(idea) < len(all_ideas):
		return
	entry = progress(evidence).get(cint(idea), {})
	sure = confidence in ("fairly sure", "certain")
	_update(
		evidence,
		cint(idea),
		misses=cint(entry.get("misses")) + 1,
		sure_misses=cint(entry.get("sure_misses")) + int(sure),
	)


def forgive_miss(evidence_name: str, idea: int, moment: str) -> bool:
	"""Take back the miss an exercise counted when its own answer key was wrong, once per exercise,
	so the tutor's mistake does not send the learner back to an idea they had right."""
	evidence, all_ideas = _record(evidence_name)
	if not 0 <= cint(idea) < len(all_ideas):
		return False
	entry = progress(evidence).get(cint(idea), {})
	forgiven = entry.get("forgiven") or []
	if moment in forgiven or not cint(entry.get("misses")):
		return False
	misses = cint(entry.get("misses")) - 1
	_update(
		evidence,
		cint(idea),
		misses=misses,
		sure_misses=min(cint(entry.get("sure_misses")), misses),
		forgiven=[*forgiven, moment],
	)
	return True


def miss_forgiven(evidence_name: str, moment: str) -> bool:
	"""Whether this exercise's miss was already taken back, under any idea."""
	evidence, _all_ideas = _record(evidence_name)
	return any(moment in (entry.get("forgiven") or []) for entry in progress(evidence).values())


def weakness(entry: dict) -> int:
	"""How much an idea needs another look: re-taught, missed, or confidently wrong."""
	return 2 * int(bool(entry.get("taught"))) + cint(entry.get("misses")) + 2 * cint(entry.get("sure_misses"))


def pick(questions: list[dict], weak: dict[int, int], count: int) -> list[int]:
	"""Cover every idea once (weakest first if there are too few slots), then give the remaining
	slots to weak ideas. Untagged questions from older plans fill in last."""
	by_idea: dict[int, list[int]] = {}
	untagged = []
	for i, question in enumerate(questions):
		idea = question.get("idea")
		if isinstance(idea, int) and idea >= 0:
			by_idea.setdefault(idea, []).append(i)
		else:
			untagged.append(i)
	for pool in by_idea.values():
		random.shuffle(pool)
	random.shuffle(untagged)

	ideas = sorted(by_idea, key=lambda idea: (-weak.get(idea, 0), random.random()))
	picked = [by_idea[idea].pop() for idea in ideas[:count]]
	for idea in sorted((i for i in ideas if weak.get(i, 0) > 0), key=lambda i: -weak[i]):
		while len(picked) < count and by_idea[idea] and _extra_allowed(idea, picked, questions, weak):
			picked.append(by_idea[idea].pop())
	leftovers = [i for idea in ideas for i in by_idea[idea]] + untagged
	random.shuffle(leftovers)
	picked += leftovers[: max(count - len(picked), 0)]
	return sorted(picked)


def _extra_allowed(idea: int, picked: list[int], questions: list[dict], weak: dict[int, int]) -> bool:
	"""At most one extra question per weakness point, so one weak idea can't take the whole check."""
	asked = sum(1 for i in picked if questions[i].get("idea") == idea)
	return asked <= weak.get(idea, 0)


def forget_confirmations(evidence_name: str) -> None:
	"""Untick every key idea for a lesson started again from the beginning. What the learner
	missed stays, so the final check can still come back to it."""
	evidence, _ideas = _record(evidence_name)
	state = json.loads(evidence.idea_state or "{}")
	for entry in state.values():
		entry.pop("confirmed", None)
		entry.pop("taught", None)
	evidence.db_set("idea_state", json.dumps(state), update_modified=False)


def _record(name: str):
	"""The lesson evidence that keeps the learner's key ideas, with those ideas."""
	from lms.lms.ai.learner import idea_record

	return idea_record(name)


def _update(evidence, idea: int, **values) -> None:
	state = json.loads(evidence.idea_state or "{}")
	entry = state.get(str(idea), {})
	if values.pop("confirmed", False):
		entry["confirmed"] = True
	if values.pop("taught", False):
		entry["taught"] = True
	entry.update(values)
	state[str(idea)] = entry
	evidence.db_set("idea_state", json.dumps(state), update_modified=False)
