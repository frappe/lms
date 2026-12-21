"""A learner's conversation with Lumi or a role-play character: opening it with its brief, sending
their replies, holding each turn to one question, and reading the transcript back."""

import hashlib
import json
import re
import time

import frappe
from frappe import _
from frappe.utils import cint, now_datetime, time_diff_in_seconds

from lms.lms.ai import characters, course_plan, learner, material, one_question, owner, setup


def open_tutor(title: str, member: str, brief: str):
	"""Open Lumi's teaching session for a lesson, with its brief."""
	if not frappe.db.exists("Flow Agent", setup.TUTOR):
		with owner.as_system():
			setup.ensure_agents()
	return learner_session(setup.TUTOR, title, member, brief)


def tutor_brief(
	course,
	member: str,
	key_ideas: list[dict],
	practice: dict,
	their_situations: list[str],
	about_them: str | None = None,
	taken_before: bool = False,
) -> str:
	"""What Lumi is told before a lesson of `course`: the learner, the key ideas and the material."""
	passages = _idea_passages(course, key_ideas)
	return "BRIEF\n" + json.dumps(
		{
			"your_name": characters.TUTOR_NAME,
			"learner_first_name": (frappe.db.get_value("User", member, "first_name") or "").strip(),
			"they_need_to_be_able_to": course.short_introduction or course.title,
			"has_material": material.has_material(course.name),
			"cite_sources": course_plan.cites_sources(course),
			"their_situations": their_situations,
			# From a course they took within the week: their role and work, never asked twice.
			**({"what_they_told_you_about_their_work": about_them} if about_them else {}),
			# They finished this lesson before and chose to take it again.
			**({"taken_before": True} if taken_before else {}),
			"key_ideas": [
				{
					"idea": idea["idea"],
					"heading": idea["heading"],
					"body": idea["body"],
					"from_the_material": passages.get(idea["idea"], []),
				}
				for idea in key_ideas
			],
			"what_the_practice_after_this_tests": practice,
		}
	)


def learner_session(agent: str, title: str, member: str, brief: str | None = None):
	"""A conversation the learner owns but drives only through Learning. It is opened, and its brief
	sent, as the system: learners hold no create or write on Flow Session, so Flow's own API cannot
	start or steer one around Learning's checks. Owned by them, they can read it, and Flow runs its
	tools as them."""
	from frappe.flow.lib.session import new_session

	with owner.as_system():
		session = new_session(agent, title=title, approval_mode="Auto-approve")
		frappe.db.set_value("Flow Session", session.name, "owner", member, update_modified=False)
		session.owner = member
		if brief:
			session.chat(brief)
	return session


def send_reply(session: str, message: str) -> dict:
	"""The learner's reply, sent as the system once Learning has checked it is theirs to send."""
	from frappe.flow.api.api import run

	with owner.as_system():
		return run(session, message)


# Each passage handed to Lumi with a key idea is cut to this many characters.
PASSAGE_CHARS = 900
PASSAGES_PER_IDEA = 2


def _idea_passages(course, key_ideas: list[dict]) -> dict[int, list[str]]:
	"""What the material says for each key idea. Lumi searched for it mid-lesson, and every
	search made the learner wait, so it is found once per plan, before the lesson, and kept."""
	if not material.has_material(course.name):
		return {}
	key = _passages_key(course, key_ideas)
	found = frappe.cache.get_value(key)
	if found is None:
		from lms.lms.ai.tools import _search

		found = {}
		for idea in key_ideas:
			hits = _search(course.knowledge_base, f"{idea['heading']}. {idea['body']}")[:PASSAGES_PER_IDEA]
			found[idea["idea"]] = [f"[{hit['source']}] {hit['content'][:PASSAGE_CHARS]}" for hit in hits]
		frappe.cache.set_value(key, found, expires_in_sec=7 * 24 * 60 * 60)
	return found


def _passages_key(course, key_ideas: list[dict]) -> str:
	"""One key for the same ideas over the same material, so only the first lesson searches.
	It was built with `frappe.generate_hash`, which is random: every lesson searched again.
	The material is counted by what has been read in full, with its last change: a page that
	finishes reading, a web page tried again or a source removed each make a new key, so Lumi
	never quotes what is gone and never misses what was still being read."""
	ideas = "|".join(f"{idea.get('heading') or ''}:{idea.get('body') or ''}" for idea in key_ideas)
	indexed = frappe.get_all(
		material.SOURCE_DOCTYPE,
		filters={"knowledge_base": course.knowledge_base, "status": "Completed"},
		fields=[{"COUNT": "*", "as": "parts"}, {"MAX": "modified", "as": "changed"}],
	)[0]
	sources = f"{course.knowledge_base}|{indexed.parts}|{indexed.changed}"
	digest = hashlib.sha256(f"{sources}|{ideas}".encode()).hexdigest()[:16]
	return f"lms:idea-passages:{course.name}:{digest}"


def practice_tests(roleplays: list[dict], questions: list[dict]) -> dict:
	"""The role-plays' tasks and rubrics, and the check's questions without their answers: the brief
	is a message in the learner's own session, which they can read before they take the check."""
	tests: dict = {}
	if roleplays:
		tests["role_plays"] = [
			{
				"task": content.get("learner_task"),
				"graded_on": [f"{c.get('criterion')}: {c.get('good')}" for c in content.get("rubric") or []],
			}
			for content in roleplays
		]
	asked = [q.get("question") for q in questions if q.get("question")]
	if asked:
		tests["check_questions"] = asked
	return tests


def opening(session_name: str) -> str | None:
	"""The first reply, once it is finished."""
	# Asked every second while the opening is written: syncing then would race the flow server
	# for the session's row on every poll, so wait for the run to end before reading anything.
	# A run still open after a few seconds may have ended without telling this site, so it is
	# synced then, at most once every few seconds.
	started = frappe.db.get_value("Flow Run", {"session": session_name, "status": "Running"}, "creation")
	if started:
		if not _sync_stalled(session_name, started):
			return None
		if frappe.db.exists("Flow Run", {"session": session_name, "status": "Running"}):
			return None
	turns = transcript(session_name)
	replies = [turn["text"] for turn in turns if turn["speaker"] == "Character"]
	if not replies:
		return None
	return one_question.check_turn(session_name).get(replies[-1].strip(), replies[-1])


# How long an opening's run may stay open before its session is synced, and how often after.
OPENING_STALLED_AFTER = 5
OPENING_SYNC_EVERY = 3


def _sync_stalled(session_name: str, started) -> bool:
	"""Sync a session whose opening has run past the usual few seconds; whether it synced now."""
	if time_diff_in_seconds(now_datetime(), started) < OPENING_STALLED_AFTER:
		return False
	key = frappe.cache.make_key(f"lms:opening-sync:{session_name}")
	# nosemgrep: frappe-cache-breaks-multitenancy - make_key prefixes the site's db_name; set_value has no nx
	if not frappe.cache.set(key, 1, nx=True, ex=OPENING_SYNC_EVERY):
		return False
	with owner.as_system():
		sync_session(session_name)
	return True


ROLEPLAY_EXCHANGES = 4


# Added by the server to the learner's last reply, so the character knows to close. The chat
# and the grader never see it. Kept in step with SYSTEM_NOTE in useFlowChat.ts.
SYSTEM_NOTE = "\n\n[SYSTEM NOTE] "
ALL_COVERED_NOTE = (
	"The learner has covered every point. Answer with a short closing line in character, and ask "
	"no new question."
)
LAST_REPLY_NOTE = (
	"That was the learner's last reply. Answer it with a short closing line in character, "
	"and ask no new question."
)


def roleplay_reply(session: str, message: str) -> dict:
	"""Send the learner's reply to a role-play, marking their last one so the character closes."""
	conversation = learner.for_session(session, frappe.session.user, kind="roleplay")
	if not conversation:
		frappe.throw(_("This conversation is not one of your role-plays."), frappe.PermissionError)
	content = conversation.content
	said = [turn["text"] for turn in transcript(session) if turn["speaker"] == "Learner"]
	replies = sum(1 for text in said if counts_as_reply(text))
	limit = roleplay_reply_cap(content)
	if replies >= limit or len(said) >= 2 * limit:
		frappe.throw(_("That's all your replies. See how you did."), title=_("Conversation Over"))
	last = replies + 1 == limit and counts_as_reply(message)
	message = one_question.with_what_they_saw(session, message)
	if last:
		message = message + SYSTEM_NOTE + LAST_REPLY_NOTE
	elif note := points_note(content, covered_points(session)):
		message = message + SYSTEM_NOTE + note
	return send_reply(session, message)


def points_note(content: dict, covered: list[int]) -> str:
	"""What the character still has to steer the learner to, sent with each of their replies."""
	rubric = content.get("rubric") or []
	open_points = [f"{i}. {row.get('criterion')}" for i, row in enumerate(rubric) if i not in covered]
	if not rubric:
		return ""
	if not open_points:
		return ALL_COVERED_NOTE
	return (
		"Points still to cover: " + "; ".join(open_points) + ". If this reply covers any of them, "
		"call cover_point for each. Then steer your next question to one that is still open."
	)


# Sent by the page, hidden like a moment's result, when a lesson turn left the learner nothing to
# answer. Kept in step with KEEP_GOING in useFlowChat.ts.
KEEP_GOING = "KEEP_GOING"
KEEP_GOING_NOTE = (
	"Your last turn ended without a question or an exercise, so the learner has nothing to answer. "
	"This note is from the learning system: the learner has said nothing new, so do not thank "
	"them or react as if they had. Carry on from where you stopped: ask your next question, or "
	"show the next exercise. Do not repeat what you already said."
)


def lesson_reply(session: str, message: str) -> dict:
	"""Send the learner's reply in a lesson, with what they saw of a reply that was shortened."""
	from lms.lms.ai.tools import free_turn_moment

	if not learner.for_session(session, frappe.session.user):
		frappe.throw(_("This conversation is not one of your lessons."), frappe.PermissionError)
	free_turn_moment(session)
	if message.strip() == KEEP_GOING:
		message = KEEP_GOING + SYSTEM_NOTE + KEEP_GOING_NOTE
	return send_reply(session, one_question.with_what_they_saw(session, message))


def checked_turn(session: str) -> dict:
	"""The latest turn of the learner's lesson or role-play, held to one question, and whether a
	lesson turn stopped with nothing for the learner to answer."""
	if frappe.db.get_value("Flow Session", session, "owner") != frappe.session.user:
		frappe.throw(_("This conversation is not yours."), frappe.PermissionError)
	shown = one_question.check_turn(session, teaching=_may_be_nudged(session))
	return {"shown": shown, "stalled": _stalled(session, shown)}


def _may_be_nudged(session: str) -> bool:
	"""A lesson turn that, left with nothing to answer, the page asks the tutor to carry on from.
	A turn answering that nudge is not nudged again, so it keeps its question."""
	if not _still_teaching(session):
		return False
	last = frappe.get_all(
		"Flow Session Message",
		filters={"parent": session, "role": "user"},
		pluck="content",
		order_by="idx desc",
		limit=1,
	)
	return not (last and (last[0] or "").startswith(KEEP_GOING))


def _still_teaching(session: str) -> bool:
	"""A lesson with ideas still to teach. A finished lesson is over, unless it is being gone
	through again with ideas still to teach."""
	from lms.lms.ai import ideas

	conversation = learner.for_session(session, kind="lumi")
	if not conversation:
		return False
	return not (conversation.status == "Graded" and not ideas.unconfirmed(conversation.evidence))


def _stalled(session: str, shown: dict[str, str]) -> bool:
	"""Whether the latest turn of a lesson still being taught left the learner nothing to answer."""
	if not _still_teaching(session):
		return False
	rows = frappe.get_all(
		"Flow Session Message",
		filters={"parent": session},
		fields=["role", "content", "tool_calls", "tool_call_id"],
		order_by="idx asc",
	)
	return turn_stalled(rows, shown)


def turn_stalled(rows: list[dict], shown: dict[str, str]) -> bool:
	"""A turn that asked nothing and showed no exercise, from the session's messages in order and
	what the one-question check made of its replies. A turn answering a keep-going nudge counts
	as settled, so the page never loops."""
	from lms.lms.ai.tools import exercise_shown

	last_user = max((i for i, row in enumerate(rows) if row["role"] == "user"), default=-1)
	if last_user < 0 or (rows[last_user]["content"] or "").startswith(KEEP_GOING):
		return False
	turn = rows[last_user + 1 :]
	texts = [(row["content"] or "").strip() for row in turn if row["role"] == "assistant"]
	if any("?" in shown.get(text, text) for text in texts if text):
		return False
	calls = {
		call.get("id"): call.get("name") or call.get("function", {}).get("name") or ""
		for row in turn
		if row["role"] == "assistant"
		for call in json.loads(row.get("tool_calls") or "[]")
	}
	return not any(
		row["role"] == "tool"
		and "show_moment" in calls.get(row.get("tool_call_id"), "")
		and exercise_shown(row["content"])
		for row in turn
	)


def transcription_hint(session: str, user: str) -> str:
	"""Words Whisper should expect in this conversation: the course, its key ideas, the cast."""
	return ". ".join(_conversation_words(session, user))[:600]


def spoken_names(session: str, user: str) -> list[str]:
	"""The names of this conversation, so the page can put a misheard one right: the ones its
	material uses and the cast's. Headings are left out: their first words are not names."""
	names = _conversation_words(session, user, names_only=True)
	return [name for name in names if re.fullmatch(r"[A-Z][\w-]+", name)][:40]


def _conversation_words(session: str, user: str, names_only: bool = False) -> list[str]:
	conversation = learner.for_session(session, user)
	if not conversation:
		return []
	key_ideas = conversation.key_ideas
	# The names the material uses come first: without them Whisper hears "Frappe" as "Flappy".
	words = proper_names([f"{idea['heading']}. {idea['body'] or ''}" for idea in key_ideas])
	if not names_only:
		words += [frappe.db.get_value("LMS Course", conversation.course, "title")]
		words += [idea["heading"] for idea in key_ideas]
	content = conversation.content
	words += [content.get("character")] if names_only else [content.get("character"), content.get("setting")]
	words += [member.get("name") for member in characters.CAST.values()]
	return list(dict.fromkeys(word.strip().rstrip(".") for word in words if word))


def proper_names(texts: list[str], limit: int = 15) -> list[str]:
	"""The names a text uses most: capitalised words that do not just start a sentence, and
	acronyms, such as the organisation, its documents and its teams."""
	counts: dict[str, int] = {}
	for text in texts:
		for sentence in re.split(r"(?<=[.!?:])\s+", text or ""):
			for word in re.findall(r"\b[A-Z][\w-]*[A-Za-z0-9]", sentence)[1:]:
				counts[word] = counts.get(word, 0) + 1
			first = re.match(r"\s*([A-Z]{2,}[\w-]*)", sentence)
			if first:
				counts[first.group(1)] = counts.get(first.group(1), 0) + 1
	return sorted(counts, key=lambda word: -counts[word])[:limit]


# A greeting or "can you repeat that?" is not an answer, so it does not use up a reply.
REPEAT_REQUEST = re.compile(r"\b(repeat|say (that|it) again|pardon|didn'?t (catch|hear)|come again)\b", re.I)
# A short turn that opens with one of these is small talk, not an answer: "thanks for making time".
SMALL_TALK = re.compile(r"^\W*(hi|hello|hey|thanks|thank you|ok|okay|hmm+|um+|uh+)\b", re.I)
SMALL_TALK_WORDS = 4


# Turns the page sends for the learner, which are not replies they wrote or said.
NOT_A_REPLY = ("BRIEF", "MOMENT_RESULT", KEEP_GOING)
SPOKEN_FOR_DAYS = 7


def record_spoken(session: str) -> None:
	"""A reply the learner said aloud, counted against the conversation for its product event."""
	from lms.lms import telemetry

	if not telemetry.tracking():
		return
	key = frappe.cache.make_key(f"lms_spoken_replies:{session}")
	frappe.cache.incr(key)
	frappe.cache.expire(key, SPOKEN_FOR_DAYS * 24 * 60 * 60)


def reply_counts(session: str) -> dict[str, int]:
	"""How many replies the learner sent in the conversation, and how many of them they said aloud."""
	sent = frappe.get_all(
		"Flow Session Message", filters={"parent": session, "role": "user"}, pluck="content"
	)
	replies = sum(1 for text in sent if not (text or "").lstrip().startswith(NOT_A_REPLY))
	# nosemgrep: frappe-cache-breaks-multitenancy - the key is made with make_key, which adds the site
	spoken = cint(frappe.cache.get(frappe.cache.make_key(f"lms_spoken_replies:{session}")))
	return {"replies": replies, "spoken_replies": min(spoken, replies)}


def counts_as_reply(text: str) -> bool:
	"""Whether a learner's turn counts towards their replies. The page counts the same way. A short
	answer counts: "yes" or "in writing" answers the character's question as fully as a sentence."""
	text = (text or "").strip()
	if not text or REPEAT_REQUEST.search(text):
		return False
	return not (len(text.split()) <= SMALL_TALK_WORDS and SMALL_TALK.search(text))


def roleplay_exchanges(content: dict) -> int:
	"""How many replies the role-play is written for."""
	return min(max(int(content.get("exchanges") or ROLEPLAY_EXCHANGES), 2), 8)


def roleplay_reply_cap(content: dict) -> int:
	"""The most replies a learner gets. With points to cover, the conversation goes on until
	they are all covered, up to twice the replies it is written for, so it always ends."""
	exchanges = roleplay_exchanges(content)
	return min(exchanges * 2, 12) if content.get("rubric") else exchanges


def roleplay_brief(content: dict, learner_situations: list[str] | None = None) -> str:
	# Setting and task are written to the learner ("you are the member of staff"), so they go
	# under the learner's name: a character handed them as its own plays the learner instead.
	return "BRIEF\n" + json.dumps(
		{
			"the_learners_own_situations": learner_situations or [],
			"you_play": content.get("character"),
			"your_role": content.get("character_role"),
			"personality": " ".join(
				part
				for part in (
					characters.CAST.get(content.get("cast"), {}).get("personality"),
					content.get("personality"),
				)
				if part
			),
			"scene_as_told_to_the_learner": content.get("setting"),
			"what_the_learner_must_do": content.get("learner_task"),
			"your_opening_line": content.get("opening_line"),
			"learner_replies": roleplay_exchanges(content),
			"most_replies": roleplay_reply_cap(content),
			"what_counts": [
				{"point": i, "criterion": row.get("criterion"), "good": row.get("good")}
				for i, row in enumerate(content.get("rubric") or [])
			],
		}
	)


# The points of a role-play the learner has covered, as the character judged them while talking.
POINTS_TTL = 7 * 24 * 60 * 60


def _points_key(session: str) -> str:
	return f"lms:roleplay-points:{session}"


def covered_points(session: str) -> list[int]:
	return sorted(frappe.cache.get_value(_points_key(session)) or [])


def cover_point(session: str, user: str, point: int) -> list[int]:
	"""Record one covered point and tell the learner's page."""
	covered = sorted({*covered_points(session), int(point)})
	frappe.cache.set_value(_points_key(session), covered, expires_in_sec=POINTS_TTL)
	frappe.publish_realtime(
		"lms_roleplay_points", {"session": session, "points": covered}, user=user, after_commit=False
	)
	return covered


def roleplay_points(session: str) -> list[int]:
	"""The points of the learner's role-play covered so far."""
	if frappe.db.get_value("Flow Session", session, "owner") != frappe.session.user:
		frappe.throw(_("This conversation is not yours."), frappe.PermissionError)
	return covered_points(session)


# A session's row is written by the flow server as a reply lands, so a sync can find it changed
# since this request first read it. Each try reads it afresh in a new transaction.
SYNC_TRIES = 3


def sync_session(session_name: str) -> None:
	"""Record the flow server's latest turns. Call before this request writes anything: a retry
	rolls the transaction back."""
	for attempt in range(1, SYNC_TRIES + 1):
		try:
			frappe.get_doc("Flow Session", session_name).sync()
			return
		except (frappe.TimestampMismatchError, frappe.QueryDeadlockError):
			if attempt == SYNC_TRIES:
				raise
			frappe.db.rollback()
			time.sleep(0.2 * attempt)


def transcript(session_name: str) -> list[dict]:
	"""The learner and character turns, without the brief that opened the session."""
	sync_session(session_name)
	messages = frappe.get_all(
		"Flow Session Message",
		filters={"parent": session_name, "role": ("in", ("user", "assistant"))},
		fields=["role", "content"],
		order_by="idx asc",
	)
	turns = [
		{
			"speaker": "Learner" if m.role == "user" else "Character",
			"text": m.content.split(SYSTEM_NOTE)[0],
		}
		for m in messages
		if m.content
	]
	return turns[1:] if turns and turns[0]["text"].startswith("BRIEF") else turns
