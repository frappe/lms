"""One question per turn, checked in code.

Lumi and the role-play cast are told to ask one thing at a time, and the fast model still asks
two now and then: two questions in a row, a second message after a tool, or two asks joined with
", and" in one sentence. The page holds a turn's questions back until the turn ends, then asks for
it here: the turn keeps only its first ask, and the model is told on the next message what the
learner actually saw. The edit is plain text, so it is instant and always holds; a model asked to
rewrite was slower than the reply itself and sometimes answered in character instead.
"""

import json
import re

import frappe

# A second ask joined to the first inside one question: "..., and what is the reference?", or
# "..., and after that how many days?"
JOINED_ASK = re.compile(
	r",\s*and\s+(?:(?:then|also|next|finally|after that)\s*,?\s+)?"
	r"(what|which|who|whom|whose|where|when|why|how|do|does|did|can|could|would|will|is|"
	r"are|was|were|have|has|should)\b",
	re.I,
)
# The tutor saying what it is about to do with its own tools ("I'll confirm that one.") is noise
# to the learner: the page shows their progress. Prompts and tool replies alone did not stop it.
NARRATION = re.compile(
	r"^(?:\w+,\s*(?:and\s+)?)?(?:I['’]?ll|I will|let me|I['’]?m going to|I am going to)\s+"
	r"(?:now\s+)?(?:confirm|tick|mark)\b",
	re.I,
)
# A sentence ends at a full stop, question or exclamation mark followed by a space or the end of
# the text. The dot inside frappe.io, 2.5 or e.g. ends nothing: split there, a reply that lost one
# sentence was joined back as "frappe. io". A closing quote or bracket may follow the mark, and a
# line break ends a sentence too, as it starts one in SENTENCE_START. Kept in step with
# oneQuestion.ts.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=[.!?][\"')\]”’])\s+|\s*\n\s*")
# Where the sentence holding a question starts: after a full stop or exclamation mark, and any
# closing quote or bracket, followed by a space, or after a line break.
SENTENCE_START = re.compile(r"[.!][\"')\]”’]*(?=\s)|\n")
# A short line that only hands an exercise over, such as "Over to you." or "Here's the first
# one.": the exercise says what to do, so the line adds nothing and the voice reads it out.
HANDOVER = re.compile(
	r"^(?:\w+,\s*)?(?:over to you|your turn|here['’]?s (?:the|your|another|one|a)\b|"
	r"(?:i['’]?ve|i have) put|the exercise is|(?:take|have) a (?:look|go)|take your time with|"
	r"go ahead and|pick (?:the|whichever|one)|give (?:it|this|that) a go)",
	re.I,
)
# An ask with no question mark: "I'd like to know how you handled it." The learner answers it
# as they would a question, so the turn has asked, and a second message must not ask again.
# Only an invitation that opens the last sentence counts. A closing courtesy such as "Let me know
# if anything is unclear." asks for nothing, and counting it hid the turn's real question.
INVITATION = re.compile(
	r"^(?:\w+,\s*)?(?:I['’]?d (?:like|love) to (?:know|hear)|I would (?:like|love) to (?:know|hear)|"
	r"tell me (?:what|how|about|why|when|where|who|which)\b|walk me through|I['’]?m curious|"
	r"I am curious|(?:share|describe) (?:what|how|one|a time)\b)",
	re.I,
)
# Longer than this, a sentence is teaching something, whatever it starts with.
NARRATION_WORDS = 8
# The tutor reading out its own checklist ("Only the timeline is left, and it's the last piece.")
# is its task list, not the learner's: the page shows their progress. A line like this runs a
# little longer than a tool announcement, so it has its own limit.
PROGRESS = re.compile(
	r"\b(?:the|one)\s+last\s+idea\s*[.!]?$|\bideas?\s+(?:is|are)\s+(?:still\s+)?left\b|"
	r"\b(?:one|two|three|just one|only one)\s+(?:more\s+)?ideas?\s+(?:left|to go)\b",
	re.I,
)
PROGRESS_WORDS = 14
# What the learner saw stays known for this long, for the next message to carry.
SEEN_FOR = 24 * 60 * 60


def check_turn(session_name: str) -> dict[str, str]:
	"""The replies of the session's latest turn that must change, as {original: shown}."""
	texts = _latest_turn(session_name)
	changed = {}
	asked = False
	for text in texts:
		plain = without_narration(text)
		shown = after_the_ask(plain) if asked else one_ask(plain)
		asked = asked or asks(shown)
		if shown != text:
			changed[text] = shown
	# Tell the tutor only when an ask was cut: a dropped "I'll confirm that now" leaves nothing
	# they could expect an answer to.
	if any(shown != without_narration(original) for original, shown in changed.items()):
		seen = " ".join(changed.get(text, text) for text in texts if changed.get(text, text))
		frappe.cache.set_value(_seen_key(session_name), seen, expires_in_sec=SEEN_FOR)
	return changed


def with_what_they_saw(session_name: str, message: str) -> str:
	"""The learner's next message, with a note on what they saw of a reply that was shortened."""
	from lms.lms.ai.conversation import SYSTEM_NOTE

	seen = frappe.cache.get_value(_seen_key(session_name))
	if not seen:
		return message
	frappe.cache.delete_value(_seen_key(session_name))
	return (
		message
		+ SYSTEM_NOTE
		+ f"Your last reply reached the learner shortened to one question: {json.dumps(seen)} They "
		"never saw anything else you asked, so do not expect an answer to it."
	)


def one_ask(text: str) -> str:
	"""The reply up to the end of its first question, with any second ask joined to it cut off."""
	end = (text or "").find("?")
	if end < 0:
		return text
	start = max((mark.end() for mark in SENTENCE_START.finditer(text, 0, end)), default=0)
	question = text[start : end + 1]
	joined = JOINED_ASK.search(question)
	if not joined and "?" not in text[end + 1 :]:
		return text
	if joined:
		question = question[: joined.start()].rstrip(" ,;") + "?"
	return (text[:start] + question).strip()


def without_narration(text: str) -> str:
	"""The reply without sentences that only announce a tool call, such as "I'll tick that off."."""
	# Split keeping what stood between the sentences, so a dropped line leaves the line breaks of
	# the rest, such as a list after it, as they were.
	parts = re.split(f"({SENTENCE_END.pattern})", (text or "").strip())
	if not any(_narrates(part) for part in parts[::2] if part):
		return text
	shown, gap = "", ""
	for i, part in enumerate(parts):
		if i % 2:
			gap = gap if "\n" in gap else part
		elif part and not _narrates(part):
			shown += (gap if shown else "") + part
			gap = ""
	return shown


def _sentences(text: str | None) -> list[str]:
	return [sentence for sentence in SENTENCE_END.split((text or "").strip()) if sentence]


def _narrates(sentence: str) -> bool:
	"""A short statement, never a question, that only says what the tutor is about to tick, what
	is left on its checklist, or only hands an exercise over."""
	if sentence.endswith("?"):
		return False
	words = len(sentence.split())
	return (
		bool(NARRATION.search(sentence) or HANDOVER.search(sentence))
		and words <= NARRATION_WORDS
		or (bool(PROGRESS.search(sentence)) and words <= PROGRESS_WORDS)
	)


def asks(text: str) -> bool:
	"""Whether a reply leaves the learner something to answer: a question, or an invitation in
	its last sentence."""
	sentences = _sentences(text)
	return "?" in (text or "") or bool(sentences and INVITATION.search(sentences[-1]))


def after_the_ask(text: str) -> str:
	"""A later reply in a turn that already asked. One that asks again is a second go at the same
	turn, thanks and all, so none of it shows: with only its question cut, the learner got two
	messages that both opened with a thank you. One that only tells them something stays."""
	return "" if asks(text) else text


def _latest_turn(session_name: str) -> list[str]:
	"""The assistant's replies since the learner's last message, in order."""
	from lms.lms.ai.conversation import sync_session

	sync_session(session_name)
	rows = frappe.get_all(
		"Flow Session Message",
		filters={"parent": session_name, "role": ("in", ("user", "assistant"))},
		fields=["role", "content"],
		order_by="idx asc",
	)
	turn: list[str] = []
	for row in rows:
		if row.role == "user":
			turn = []
		elif (row.content or "").strip():
			turn.append(row.content.strip())
	return turn


def _seen_key(session_name: str) -> str:
	return f"lms:one-question-seen:{session_name}"
