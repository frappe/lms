"""What a learner told the tutor about their own work, kept on the assignment so every later
conversation can build on it instead of on a cast story. Like their role, it is forgotten seven
days after their last lesson."""

import json
import re

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, now_datetime

MAX_SITUATIONS = 5
MAX_LENGTH = 300


def recall(assignment: Document) -> list[str]:
	"""The situations kept so far, oldest first, unless their last lesson was over a week ago."""
	from lms.lms.ai.about_learner import still_remembered

	if not still_remembered(assignment.get("learner_situations_on")):
		return []
	try:
		kept = json.loads(assignment.get("learner_situations") or "[]")
	except (TypeError, ValueError):
		return []
	return [s for s in kept if isinstance(s, str) and s.strip()]


# Two situations that share this much of their wording tell the same story.
SAME_STORY = 0.8
# One of these turns a story into its opposite, however much of the wording is shared.
NEGATION = re.compile(r"\b(?:no|not|never|none|nobody|nothing|nor|neither|without|cannot)\b|n't\b")


def _same(a: str, b: str) -> bool:
	# Words are split reliably only in the Latin script: a regex breaks Hindi words at their
	# vowel signs, so a story with any other letters is matched whole.
	if not (a.isascii() and b.isascii()):
		return a.casefold() == b.casefold()
	words_a, words_b = _words(a), _words(b)
	if not words_a or not words_b:
		return a.casefold() == b.casefold()
	if _negations(a) != _negations(b):
		return False
	return len(words_a & words_b) / len(words_a | words_b) >= SAME_STORY


def _negations(text: str) -> int:
	return len(NEGATION.findall(text.casefold()))


def _words(text: str) -> set[str]:
	return {word for word in re.findall(r"[a-z0-9]+", text.casefold()) if len(word) > 2 or word.isdigit()}


def remember(assignment_name: str, situation: str) -> list[str]:
	"""Add one situation, once, and keep only the newest few."""
	text = " ".join((situation or "").split())[:MAX_LENGTH]
	from lms.lms.ai.learner import situations_record

	assignment = situations_record(assignment_name)
	kept = recall(assignment)
	if text and not any(_same(text, s) for s in kept):
		kept = (kept + [text])[-MAX_SITUATIONS:]
		assignment.db_set(
			{"learner_situations": json.dumps(kept), "learner_situations_on": now_datetime()},
			update_modified=False,
		)
	return kept


def touch(assignment_name: str) -> None:
	"""A new lesson: what was kept stays for seven more days, unless it has lapsed already."""
	from lms.lms.ai.about_learner import REMEMBERED_FOR_DAYS

	frappe.db.set_value(
		"LMS Enrollment",
		{
			"name": assignment_name,
			"learner_situations": ("is", "set"),
			"learner_situations_on": (">", add_days(now_datetime(), -REMEMBERED_FOR_DAYS)),
		},
		"learner_situations_on",
		now_datetime(),
		update_modified=False,
	)
