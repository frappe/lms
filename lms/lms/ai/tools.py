import json
import re

"""Tools Learning's Flow agents call. Each runs as the session's owner, so each checks who that is:
a learner could start a session with any agent open to them and ask it anything."""

from typing import Annotated, Literal

import frappe
from frappe import _
from frappe.flow.lib.tool import ToolContext, tool
from frappe.utils import cint
from pydantic import BaseModel, Field, model_validator

from lms.lms.ai.characters import CastKey

SEARCH_LIMIT = 6
# A lesson with Lumi teaches at least this many key ideas; fewer is not a lesson.
MIN_KEY_IDEAS = 3
# What one lesson with Lumi can hold.
MAX_KEY_IDEAS = 12
# A check's question bank: enough that learners who retake it, or sit side by side, get different
# questions, and at least two for every key idea.
MIN_QUESTION_BANK = 25
QUESTIONS_PER_IDEA = 2


def question_bank_size(ideas: int) -> int:
	return max(MIN_QUESTION_BANK, QUESTIONS_PER_IDEA * ideas)


class FoundPage(BaseModel):
	title: str
	url: str = Field(description="The address exactly as web_search returned it")
	why: str = Field(description="Why it fits, in three to eight words")


class Point(BaseModel):
	heading: str
	body: str
	source: str = ""


class Choice(BaseModel):
	text: str
	correct: bool
	explanation: str


class Criterion(BaseModel):
	criterion: str
	good: str = Field(description="What a strong answer shows")


class Question(BaseModel):
	idea: int = Field(description="The Lesson key idea it tests, numbered from 0 in Lesson order")
	question: str
	options: list[str]
	answer_index: int = Field(description="Index of the right option, from 0")
	explanation: str
	source: str = ""


class _ActivityBase(BaseModel):
	title: str
	summary: str = Field(description="One sentence on what this activity covers")
	minutes: int


class LessonActivity(_ActivityBase):
	activity_type: Literal["Lesson"]
	points: list[Point] = Field(
		description="As many key ideas as the request and the material need",
		min_length=MIN_KEY_IDEAS,
		max_length=MAX_KEY_IDEAS,
	)


class ScenarioActivity(_ActivityBase):
	activity_type: Literal["Scenario"]
	situation: str = Field(description="The moment the learner faces, in 1 to 3 sentences")
	choices: list[Choice] = Field(description="3 choices, exactly one correct")


class RolePlayActivity(_ActivityBase):
	activity_type: Literal["Role-play"]
	cast: CastKey = Field(description="The cast member whose personality fits this conversation")
	character_role: str = Field(description="Who they are to the learner, e.g. Customer, Colleague, Manager")
	personality: str = Field(
		description="How they feel and act in this situation, true to their cast personality"
	)
	setting: str
	learner_task: str = Field(description="What the learner must do in the conversation")
	opening_line: str = Field(description="The character's first line")
	exchanges: int = Field(
		4, ge=2, le=8, description="How many times the learner replies. Usually 4; 3 for a simple task"
	)
	rubric: list[Criterion] = Field(description="3 or 4 criteria")
	pass_mark: int = Field(70, description="Usually 70")


class CheckActivity(_ActivityBase):
	activity_type: Literal["Check"]
	questions: list[Question] = Field(
		description=f"A question bank of at least {MIN_QUESTION_BANK} questions, spread evenly over the Lesson key ideas with at least {QUESTIONS_PER_IDEA} for each, each tagged with its idea"
	)


Activity = Annotated[
	LessonActivity | ScenarioActivity | RolePlayActivity | CheckActivity,
	Field(discriminator="activity_type"),
]


_UNITS = (
	"one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
	"sixteen seventeen eighteen nineteen"
).split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMBER_WORDS = {word: n for n, word in enumerate(_UNITS, 1)} | {
	f"{ten}{joint}{unit}".strip("- "): 10 * t + u
	for t, ten in enumerate(_TENS, 2)
	for u, unit in enumerate(["", *_UNITS[:9]])
	for joint in ("-", " ")
}
# A month as thirty days, the way a policy's "three months" and "ninety days" are read as one.
_DAYS_IN = {"day": 1, "week": 7, "month": 30, "year": 360}
_TIME_SPAN = re.compile(r"(\d+|[a-z]+(?:[- ][a-z]+)?)\s+(day|week|month|year)s?\b")


def days_in(text: str) -> int | None:
	"""The length of time a short piece names, in days: "ninety days" and "3 months" are both 90.
	None when it names none, or one this cannot read, such as a range or a number past 99."""
	span = _time_span(text)
	return span[0] if span else None


def says_the_same(one: str, other: str) -> bool:
	"""Whether two pieces give the same length of time in other words or units, with the same
	words around it: "ninety days" and "three months", but not "within" and "after" three months."""
	first, second = _time_span(one), _time_span(other)
	return bool(first and second) and first == second and one.strip().lower() != other.strip().lower()


def _time_span(text: str) -> tuple[int, str] | None:
	"""The days a piece's length of time comes to, and the piece's other words."""
	text = text.lower()
	found = _TIME_SPAN.search(text)
	if not found:
		return None
	amount, unit = found.groups()
	start = found.start()
	if amount.isdigit():
		number = int(amount)
	elif amount in _NUMBER_WORDS:
		number = _NUMBER_WORDS[amount]
	else:
		# "within three months": the word before the number is not part of it. A number or a
		# joining word there is ("one hundred twenty", "two to three"), and that is left unread.
		before, _, last = amount.rpartition(" ")
		unread = before in _NUMBER_WORDS or before in ("to", "or", "and", "hundred", "thousand")
		number = None if unread or not before else _NUMBER_WORDS.get(last)
		start += len(before) + 1
	if not number:
		return None
	around = " ".join((text[:start] + " " + text[found.end() :]).split()).strip(" .")
	return number * _DAYS_IN[unit], around


class _MomentBase(BaseModel):
	idea: int = Field(description="The key idea this moment checks, numbered from 0 as in the brief")


class Segment(BaseModel):
	text: str
	is_issue: bool = Field(description="True when this part is what the learner should spot")
	reply_from: CastKey | None = Field(
		None,
		description="Only in a chat thread: the other cast member, when this message is their reply. "
		"It shows on the other side, cannot be tapped and is never an issue.",
	)
	from_you: bool = Field(
		False,
		description="Only in a chat thread: true when the learner sent this message. It shows on "
		"their side, cannot be tapped and is never an issue.",
	)
	time: str | None = Field(
		None,
		description="Only in a chat thread: when this message was sent, shown above it, e.g. Mon 10:12 "
		"AM or Yesterday, 6:40 PM. Set it on the first message and wherever the chat picks up later.",
	)


class SpotMoment(_MomentBase):
	kind: Literal["spot"]
	prompt: str = Field(
		description="What to look for, e.g. Tap every part of this message that crosses the line"
	)
	segments: list[Segment] = Field(
		description="The message, a scene or a document, split into 4 to 10 tappable parts, 1 to 3 of them issues. "
		"In a chat thread the learner's own messages (from_you) and any other person's replies come "
		"on top of those and are not counted"
	)
	cast: CastKey | None = Field(
		None,
		description="Only when the parts are chat or text messages one cast member sent: that member. "
		"They then show as a chat thread, one message each, with any reply from the other person "
		"(reply_from) on the other side. Leave out for a scene, an email or a document.",
	)
	sender: str | None = Field(
		None,
		max_length=40,
		description="Only when the parts are chat or text messages from someone outside the cast: "
		"who sent them, in two or three words, e.g. A colleague or Your manager. They show as a chat "
		"thread, as with cast. Leave out when cast is set, and for a scene, an email or a document.",
	)
	channel: str | None = Field(
		None, description="With cast or sender: where it was sent, in two or three words, e.g. Team chat"
	)


class OrderMoment(_MomentBase):
	kind: Literal["order"]
	prompt: str
	steps: list[str] = Field(
		description=(
			"3 to 6 steps in the order a person really does them, first step first, and only steps "
			"inside the moment the prompt names. Each step must come after the one before it; separate "
			"rules or things that happen at different times are not a sequence, so use another kind "
			"for them. This order is the answer key: never shuffle it "
			"yourself, the page shuffles them for the learner"
		)
	)


class RateMoment(_MomentBase):
	kind: Literal["rate"]
	prompt: str = Field(description="The question, e.g. How serious is this?")
	situation: str
	low_label: str = Field(description="Label for the low end, e.g. Fine")
	high_label: str = Field(description="Label for the high end, e.g. Report it now")
	answer: int = Field(description="Where the material puts it, from 0 to 100")


class BetOption(BaseModel):
	text: str
	correct: bool


class BetMoment(_MomentBase):
	"""No longer set: the prompt does not name it. A lesson begun before that still holds the
	tool as it was, so a call of this kind is taken and shown as a plain choice."""

	kind: Literal["bet"]
	question: str
	options: list[BetOption] = Field(description="Retired. Use choose instead.")


class ChooseOption(BaseModel):
	text: str
	correct: bool
	why: str = Field(description="One sentence on why this is or is not the better choice")


class ChooseMoment(_MomentBase):
	kind: Literal["choose"]
	prompt: str
	options: list[ChooseOption] = Field(
		description="3 short options, exactly one better, the others as tempting as it"
	)


class BuildSlot(BaseModel):
	label: str = Field(description="What goes here, e.g. Debit, Credit, First step")
	answer: str = Field(description="The piece that belongs in this slot")


class BuildMoment(_MomentBase):
	kind: Literal["build"]
	prompt: str
	slots: list[BuildSlot] = Field(description="2 to 5 slots to fill")
	extra_pieces: list[str] = Field(default_factory=list, description="0 to 3 plausible wrong pieces")


class SortItem(BaseModel):
	text: str
	bucket: int = Field(description="The bucket this item belongs in, numbered from 0")


class SortMoment(_MomentBase):
	kind: Literal["sort"]
	prompt: str
	buckets: list[str] = Field(
		description="2 or 3 groups that split the items on one clear rule, each named plainly for what is in it"
	)
	items: list[SortItem] = Field(description="4 to 8 short items, each in exactly one bucket")

	@model_validator(mode="after")
	def _buckets_exist(self):
		for item in self.items:
			if not 0 <= item.bucket < len(self.buckets):
				raise ValueError(f"bucket {item.bucket} does not exist; buckets are numbered from 0")
		return self


class MatchPair(BaseModel):
	left: str
	right: str


class MatchMoment(_MomentBase):
	kind: Literal["match"]
	prompt: str
	pairs: list[MatchPair] = Field(description="3 to 5 pairs; the right sides are shuffled for the learner")


class FillMoment(_MomentBase):
	kind: Literal["fill"]
	prompt: str = Field(description="One line of context, e.g. Complete the rule")
	text: str = Field(description="The sentence with each blank written as ___, 1 to 3 blanks")
	answers: list[str] = Field(description="The piece for each blank, in order")
	extra_pieces: list[str] = Field(default_factory=list, description="1 to 3 plausible wrong pieces")

	@model_validator(mode="after")
	def _one_answer_per_blank(self):
		blanks = len(re.findall(r"_{3,}", self.text))
		if not blanks or blanks != len(self.answers):
			raise ValueError(f"text has {blanks} blanks written as ___ but {len(self.answers)} answers")
		return self


class ReplyMoment(_MomentBase):
	kind: Literal["reply"]
	prompt: str = Field(
		description="What they must do, e.g. Quilla asks you this in the corridor. What do you say?"
	)
	message: str = Field(description="The cast member's words, or the situation, as the learner hears it")
	cast: CastKey | None = Field(None, description="The cast member speaking, when one is")
	criteria: list[str] = Field(description="2 or 3 things a good answer does, each a short phrase")


Moment = Annotated[
	SpotMoment
	| OrderMoment
	| RateMoment
	| BetMoment
	| ChooseMoment
	| BuildMoment
	| SortMoment
	| MatchMoment
	| FillMoment
	| ReplyMoment,
	Field(discriminator="kind"),
]


class RequestPart(BaseModel):
	part: int = Field(description="The part's number in the request's Parts list")
	key_idea: str = Field(
		"",
		description="The heading of the key idea that covers it, exactly as in the plan. Empty only "
		"when the material says nothing about it, after searching for it in other words",
	)
	searched: list[str] = Field(
		default_factory=list,
		description="When key_idea is empty: the other words you searched the material for, at least "
		"two, such as fines and penalties for consequences",
	)


# Before a part of the request is reported as missing from the material, it is searched for in at
# least this many other words: material rarely uses the request's own.
MIN_OTHER_SEARCHES = 2


class GoalPlan(BaseModel):
	title: str = Field(description="A short title for the goal, 2 to 5 words")
	outcome: str = Field(description="What people will be able to do, in one sentence")
	about: str = Field(
		"", description="The course page's About text: three or four sentences, 50 to 90 words"
	)
	acknowledgement_text: str = Field(
		description="A sentence the learner can agree to, based on the material"
	)
	activities: list[Activity]
	parts: list[RequestPart] = Field(
		default_factory=list,
		description="Every part in the request's Parts list, each with the key idea that covers it",
	)


class CriterionScore(BaseModel):
	criterion: str
	score: int
	evidence: str = Field(
		description="The learner's most telling phrase, at most fifteen words, no quotation marks"
	)


@tool
def search_goal_sources(
	goal: Annotated[str, "The course name, from the Goal line of the request"],
	query: Annotated[str, "What to look for in the course's material"],
	*,
	ctx: ToolContext,
) -> list[dict]:
	"""Search the material uploaded for a course. Returns matching passages with their source."""
	_builder_step(ctx, "draft-plan")
	goal = _require_builder(goal, ctx.user)
	_note_search(ctx.session_id, query)
	return _search(_goal_knowledge_base(goal), query)


def _searches_key(session: str) -> str:
	return f"lms:plan-searches:{session}"


def _note_search(session: str, query: str) -> None:
	"""Keep what the drafter searched for, so a part it reports as not in the material was looked for."""
	queries = frappe.cache.get_value(_searches_key(session)) or []
	frappe.cache.set_value(_searches_key(session), [*queries, query.lower()][-100:], expires_in_sec=60 * 60)


def _searched_for(session: str, word: str) -> bool:
	return any(word.lower() in query for query in frappe.cache.get_value(_searches_key(session)) or [])


@tool
def save_goal_plan(
	goal: Annotated[str, "The course name, from the Goal line of the request"],
	plan: GoalPlan,
	*,
	ctx: ToolContext,
) -> str:
	"""Save the drafted activities as the course's lessons, replacing any earlier draft."""
	_builder_step(ctx, "draft-plan", counts=False)
	goal = _require_builder(goal, ctx.user)

	# A retry resends the whole conversation, which free model tiers cap per minute, so drop
	# an incomplete activity instead of rejecting the plan, unless too little would be left.
	complete = [a for a in plan.activities if not _missing_parts(a)]
	if len(complete) < MIN_ACTIVITIES:
		frappe.throw(
			_("The plan is incomplete. Fill in every part of each activity and save again: {0}").format(
				"; ".join(
					f"{a.title}: {', '.join(_missing_parts(a))}" for a in plan.activities if _missing_parts(a)
				)
			),
			title=_("Incomplete Plan"),
		)
	plan.activities = complete
	# Too few questions is put right, not dropped: a plan without its check has no test at the end.
	ideas = sum(len(a.points) for a in complete if a.activity_type == "Lesson")
	for activity in complete:
		if activity.activity_type == "Check" and len(activity.questions) < question_bank_size(ideas):
			frappe.throw(
				_(
					"The Check has {0} questions; write at least {1}, at least {2} for every key idea, and save the whole plan again."
				).format(len(activity.questions), question_bank_size(ideas), QUESTIONS_PER_IDEA),
				title=_("Too Few Questions"),
			)
	course_title = frappe.db.get_value("LMS Course", goal, "title")
	if generic := [a.title for a in complete if _generic_title(a.title, (course_title, plan.title))]:
		frappe.throw(
			_(
				'These titles name only the kind of activity or the course: {0}. Give each a title that says what it is about, such as "Raise a complaint the right way", and save the whole plan again.'
			).format("; ".join(generic)),
			title=_("Generic Titles"),
		)
	from lms.lms.ai import course_plan

	if refusal := _request_not_covered(goal, ctx.session_id, plan, complete):
		frappe.throw(refusal, title=_("Request Not Covered"))
	course_plan.apply_plan(goal, plan.model_dump())
	return _("Saved {0} activities.").format(len(complete))


def _request_not_covered(course: str, session: str, plan: GoalPlan, activities: list) -> str | None:
	"""What the plan leaves out of the admin's request, if anything. Every part is covered by a key
	idea, or reported as not in the material once searched for in other words: a request that
	says consequences finds the material's fines only by searching for fines."""
	from lms.lms.ai import course_plan

	parts = course_plan.request_parts(frappe.db.get_value("LMS Course", course, "ai_goal"))
	headings = {
		" ".join(point.heading.lower().split())
		for activity in activities
		if activity.activity_type == "Lesson"
		for point in activity.points
	}
	given = {row.part: row for row in plan.parts}
	missing = [number for number in range(1, len(parts) + 1) if number not in given]
	if missing:
		return _(
			"The plan's parts leave out part {0} of the request. List every part with the key idea "
			"that covers it, and save the whole plan again."
		).format(", ".join(str(number) for number in missing))
	for number in range(1, len(parts) + 1):
		row = given[number]
		heading = " ".join(row.key_idea.lower().split())
		if heading and heading not in headings:
			return _(
				'Part {0} names the key idea "{1}", which the plan does not have. Name a key idea '
				"heading exactly as in the plan, and save the whole plan again."
			).format(number, row.key_idea)
		searched = {word.strip().lower() for word in row.searched if word.strip()}
		if (
			not heading
			and len({word for word in searched if _searched_for(session, word)}) < MIN_OTHER_SEARCHES
		):
			return _(
				'No key idea covers part {0}, "{1}". Material rarely uses the words of the request: call search_goal_sources for what the part means there, in at least {2} other words, such as fines and penalties for consequences. Cover it with a key idea when the material has it, and save the whole plan again.'
			).format(number, parts[number - 1], MIN_OTHER_SEARCHES)
	return None


# The goals the outcome writer offers: how much each covers, and how many sentences it holds.
GOAL_SCOPES = {"every_key_point": (3, MAX_KEY_IDEAS), "essentials": (4, 6), "refresher": (3, 3)}


@tool
def save_suggested_outcome(
	goal: Annotated[str, "The course name, from the Goal line of the request"],
	every_key_point: Annotated[
		list[str], "One sentence for each point you kept, at most the request's limit"
	],
	essentials: Annotated[list[str], "One sentence for each of the five or six points that matter most"],
	refresher: Annotated[list[str], "Three sentences, the points people most often get wrong"],
	*,
	ctx: ToolContext,
) -> str:
	"""Offer the admin three goals to pick from, each a list of sentences that each become a key
	idea; nothing is saved until they choose one."""
	_builder_step(ctx, "suggest-outcomes")
	goal = _require_builder(goal, ctx.user)
	from lms.lms.ai.outcome import offer

	goals = {"every_key_point": every_key_point, "essentials": essentials, "refresher": refresher}
	if unfit := _unfit_goal(goals):
		frappe.throw(unfit, title=_("Goal Does Not Split"))
	labels = {
		"every_key_point": _("Every key point"),
		"essentials": _("The essentials"),
		"refresher": _("Quick refresher"),
	}
	offer(
		goal,
		ctx.session_id,
		[{"label": labels[scope], "outcome": _as_goal(sentences)} for scope, sentences in goals.items()],
	)
	return _("Suggested.")


def _unfit_goal(goals: dict[str, list[str]]) -> str | None:
	"""Each sentence of a goal becomes a key idea at its full stops and semicolons, so a sentence
	that splits would turn one point into two, and a goal needs as many sentences as its scope."""
	for scope, sentences in goals.items():
		least, most = GOAL_SCOPES[scope]
		sentences = [sentence.strip() for sentence in sentences if sentence.strip()]
		if not least <= len(sentences) <= most:
			return _("{0} needs {1} to {2} sentences, not {3}. Save all three again.").format(
				scope, least, most, len(sentences)
			)
		for sentence in sentences:
			if re.search(r";|[.!?]\s+\S", sentence):
				return _(
					"In {0}, this is more than one sentence: {1} Write it as one sentence with no semicolon, "
					"then save all three again."
				).format(scope, sentence)
	return None


def _as_goal(sentences: list[str]) -> str:
	return " ".join(
		sentence if sentence[-1] in ".!?" else f"{sentence}."
		for sentence in (sentence.strip() for sentence in sentences)
		if sentence
	)


@tool
def offer_key_ideas(
	goal: Annotated[str, "The course name, from the Goal line of the request"],
	ideas: Annotated[list[Point], "New key ideas, no more than the request's At most line"],
	*,
	ctx: ToolContext,
) -> str:
	"""Offer the admin new key ideas for the lesson; nothing is saved until they save the lesson."""
	_builder_step(ctx, "add-key-ideas")
	goal = _require_builder(goal, ctx.user)
	from lms.lms.ai.more_ideas import offer

	offer(goal, ctx.session_id, [idea.model_dump() for idea in ideas])
	return _("Suggested.")


@tool
def save_check_questions(
	goal: Annotated[str, "The course name, from the Goal line of the request"],
	check: Annotated[str, "The lesson name, from the Check line of the request"],
	questions: Annotated[list[Question], "The whole new question bank"],
	*,
	ctx: ToolContext,
) -> str:
	"""Replace the check's question bank with these questions."""
	_builder_step(ctx, "write-questions")
	goal = _require_builder(goal, ctx.user)
	from lms.lms.ai import check_questions

	if frappe.db.get_value("Course Lesson", check, "course") != goal:
		frappe.throw(_("That check is not in this course."), frappe.PermissionError)
	saved = check_questions.replace(check, ctx.session_id, [q.model_dump() for q in questions])
	return _("Saved {0} questions.").format(saved)


@tool
def offer_material(
	goal: Annotated[str, "The course name, from the Goal line of the request"],
	pages: Annotated[list[FoundPage], "Five to eight pages from web_search, or none when nothing fits"],
	*,
	ctx: ToolContext,
) -> str:
	"""Offer the author web pages to pick from; nothing is added until they choose."""
	_builder_step(ctx, "find-material")
	goal = _require_builder(goal, ctx.user)
	from lms.lms.ai.find_material import offer

	offer(goal, ctx.session_id, [page.model_dump() for page in pages])
	return _("Offered.")


@tool
def search_my_goal_sources(
	query: Annotated[str, "What the learner asked about"],
	*,
	ctx: ToolContext,
) -> list[dict]:
	"""Search the material of the course this learner is taking."""
	from lms.lms.ai import learner, material

	conversation = learner.for_session(ctx.session_id, ctx.user)
	course = conversation and conversation.course
	if not course:
		frappe.throw(_("This conversation is not linked to a course."), frappe.PermissionError)
	if not material.has_material(course):
		return [{"source": "", "content": NO_MATERIAL_HIT}]
	return _search(_goal_knowledge_base(course), query)


# A course without material: the search itself says there is nothing to cite.
NO_MATERIAL_HIT = (
	"This course has no material, so there is nothing to cite. Answer from widely accepted practice, "
	"say it is general guidance, and send them to their manager for anything specific to their organisation."
)


@tool
def show_moment(moment: Moment, *, ctx: ToolContext) -> str:
	"""Put an interactive exercise in front of the learner instead of asking in plain text: spot the
	issue, put steps in order, rate a situation, choose between options, build something from pieces, group items, match pairs, fill the blanks,
	or reply in their own words. Their answer arrives as their next message.

	Call it once per turn, on its own: never several calls in one reply. The next exercise comes
	after they answer this one.

	Any person in it is Brannoc, Quilla, Fenwick, Odalie or Tavish, never any other name; a role
	with no cast fit stays nameless, such as a contractor or your manager."""
	if not _exercises_agreed(ctx.session_id):
		# The page leaves a moment off screen when its result starts with NOT_SHOWN.
		return NOT_SHOWN + _(
			"You have not asked whether they are ready. Your reply already reacted to their answer, "
			"so do not praise or sum it up again: just ask in one short line whether they are ready "
			"to try a few quick exercises, and end your turn. Call begin_exercises when they say "
			"yes, then show the moment."
		)
	if _answer_stands_out(moment):
		return NOT_SHOWN + _(
			"The right option is much longer than the others, which gives the answer away. Make "
			"every option about the same length, by shortening the right one or adding a real "
			"detail to the others, then call show_moment again straight away. Write no text before "
			"it: the learner has already heard your line."
		)
	if refusal := (
		_reply_out_of_place(moment)
		or _answer_in_other_words(moment)
		or _blank_given_away(moment)
		or _item_names_a_group(moment)
		or _kind_repeated(ctx.session_id, moment)
		or _learner_named(ctx.session_id, moment)
	):
		# Refused here, not by the model's schema: a call the schema refuses still reaches the page,
		# and the learner would see the exercise that is being sent back.
		return (
			NOT_SHOWN
			+ refusal
			+ " "
			+ _(
				"Call show_moment again straight away with that put right. Write no text before it: the "
				"learner has already heard your line."
			)
		)
	if not _claim_turn_moment(ctx.session_id):
		# A second exercise in one turn would replace the first on screen before it is answered.
		return NOT_SHOWN + _(
			"Not shown: an exercise is already on screen this turn, and only one fits in a turn. "
			"Write nothing more and wait for their answer. Next time, call show_moment once."
		)
	return _shown()


def _shown() -> str:
	return _("Shown to the learner. Your turn is over: write nothing more.")


def exercise_shown(result: str | None) -> bool:
	"""Whether a show_moment result put the exercise on screen. A refusal starts with NOT_SHOWN, and
	a call whose arguments did not fit fails with the tool's error: neither reached the learner."""
	text = (result or "").strip()
	return text.startswith("Shown to the learner.") or text == _shown()


def _turn_moment_key(session: str) -> str:
	return f"lms:turn-moment:{session}"


def _claim_turn_moment(session: str) -> bool:
	"""Whether this is the turn's first exercise. The learner's next message frees the turn."""
	# Set-if-absent in one step: a model can send two show_moment calls in one response.
	key = frappe.cache.make_key(_turn_moment_key(session))
	# nosemgrep: frappe-cache-breaks-multitenancy - make_key prefixes the site's db_name; set_value has no nx
	return bool(frappe.cache.set(key, 1, nx=True, ex=AGREED_TTL))


def free_turn_moment(session: str) -> None:
	frappe.cache.delete(frappe.cache.make_key(_turn_moment_key(session)))


# The right option may run this much longer than the longest wrong one before it gives itself away.
LENGTH_TELL = 1.25


def _answer_stands_out(moment) -> bool:
	moment = moment.model_dump() if isinstance(moment, BaseModel) else moment
	if moment.get("kind") not in ("choose", "bet"):
		return False
	options = [option for option in moment.get("options") or [] if isinstance(option, dict)]
	right = [option.get("text") or "" for option in options if option.get("correct")]
	wrong = [option.get("text") or "" for option in options if not option.get("correct")]
	return bool(right and wrong) and length_gives_away(right[0], wrong)


# A chat with fewer of the learner's own messages reads as a list of lines, not a conversation.
CHAT_MESSAGES_FROM_YOU = 2
# A chat's time label is short; a longer one is sent back, not refused by the schema.
CHAT_TIME_LENGTH = 30


def _reply_out_of_place(moment) -> str | None:
	"""What is wrong with the replies of a Spot it, if anything: they belong to a chat thread, are
	never what the learner taps, and a chat has the learner's own side of it, with a time to start."""
	moment = moment.model_dump() if isinstance(moment, BaseModel) else moment
	if moment.get("kind") != "spot":
		return None
	segments = moment.get("segments") or []
	is_chat = bool(moment.get("cast") or moment.get("sender"))
	for segment in segments:
		if not (segment.get("reply_from") or segment.get("from_you")):
			continue
		if not is_chat:
			return _("from_you and reply_from need cast or sender: only a chat thread has replies.")
		if segment.get("reply_from") and segment.get("from_you"):
			return _(
				"A message is from the learner (from_you) or from another person (reply_from), never both."
			)
		if segment.get("reply_from") and segment["reply_from"] == moment.get("cast"):
			return _("reply_from is the other person, never the cast member who sends the rest.")
		if segment.get("is_issue"):
			return _("A reply is never an issue: the learner taps only what the sender wrote.")
	if not is_chat:
		return None
	if sum(1 for segment in segments if segment.get("from_you")) < CHAT_MESSAGES_FROM_YOU:
		return _(
			"Write the chat as a conversation between the sender and the learner: add at least {0} of "
			"the learner's own short replies (from_you) between the sender's messages, each answering "
			"the message before it."
		).format(CHAT_MESSAGES_FROM_YOU)
	if segments and not segments[0].get("time"):
		return _(
			"Give the first message a time, such as Mon 10:12 AM, and a new one wherever the chat picks "
			"up later."
		)
	if any(len(segment.get("time") or "") > CHAT_TIME_LENGTH for segment in segments):
		return _("Keep each time short, as a chat shows it: Mon 10:12 AM, or Yesterday, 6:40 PM.")
	return None


def _learner_named(session: str, moment) -> str | None:
	"""The learner is "you" in an exercise. A question that names them, such as "What do you say to
	Jannat?", reads as if someone else took the lesson. Only the question is checked: the rest of an
	exercise can mention a month or a place that shares a learner's name, such as May or Jordan."""
	learner = frappe.db.get_value("Flow Session", session, "owner")
	# Sign-up can keep the whole name in first_name.
	name = ((frappe.db.get_value("User", learner, "first_name") or "").split() or [""])[0] if learner else ""
	moment = moment.model_dump() if isinstance(moment, BaseModel) else moment
	# Inside a sentence and after a word: "Mark the email" and "31 May" are not the learner.
	if len(name) < 2 or not re.search(rf"(?<=[A-Za-z,:;] ){re.escape(name)}\b", moment.get("prompt") or ""):
		return None
	return _(
		"{0} is the learner taking the exercise, so the question never names them: they are you, and "
		"anyone else is a cast member or a nameless role, such as a colleague."
	).format(name)


# Two exercises of one kind in a row are fine; a third turns the lesson into a drill.
SAME_KIND_RUN = 2
# Nor may one kind come back again and again with others between: a lesson that is mostly
# "Your call" feels like a quiz. Kinds the learner sees under one name count as one. A long
# lesson allows each a little more, so there is always a kind left to use.
KIND_PER_LESSON = 2
EXERCISES_PER_EXTRA_USE = 4
SAME_LOOK = {"bet": "choose"}
MOMENT_KINDS = ("sort", "spot", "build", "match", "order", "fill", "rate", "reply", "choose")


def _kind_repeated(session: str, moment) -> str | None:
	"""Why a moment is sent back for repeating a kind, just before or too often in the lesson."""
	moment = moment.model_dump() if isinstance(moment, BaseModel) else moment
	kind = SAME_LOOK.get(moment.get("kind"), moment.get("kind"))
	shown = [SAME_LOOK.get(answer.get("kind"), answer.get("kind")) for answer in _answered_moments(session)]
	recent = shown[-SAME_KIND_RUN:]
	in_a_row = len(recent) == SAME_KIND_RUN and all(seen == kind for seen in recent)
	allowed = max(KIND_PER_LESSON, -(-len(shown) // EXERCISES_PER_EXTRA_USE))
	if not in_a_row and shown.count(kind) < allowed:
		return None
	unused = [other for other in MOMENT_KINDS if other not in shown] or [
		other for other in MOMENT_KINDS if other != kind
	]
	return _(
		"This lesson has had {0} {1} exercises already. Check this idea with a kind it has not used "
		"yet that fits it: {2}. A sort fits any idea about telling cases apart."
	).format(shown.count(kind), kind, ", ".join(unused))


def _answer_in_other_words(moment) -> str | None:
	"""The wrong piece or option that is the right answer said another way, if a moment has one:
	the learner who picks it is right, and would be marked wrong."""
	moment = moment.model_dump() if isinstance(moment, BaseModel) else moment
	kind = moment.get("kind")
	if kind == "fill":
		right, wrong = moment.get("answers") or [], moment.get("extra_pieces") or []
	elif kind == "build":
		right = [slot.get("answer") or "" for slot in moment.get("slots") or []]
		wrong = moment.get("extra_pieces") or []
	elif kind in ("choose", "bet"):
		options = [option for option in moment.get("options") or [] if isinstance(option, dict)]
		right = [option.get("text") or "" for option in options if option.get("correct")]
		wrong = [option.get("text") or "" for option in options if not option.get("correct")]
	else:
		return None
	for piece in wrong:
		for answer in right:
			if says_the_same(piece, answer):
				return _(
					'"{0}" is the same length of time as the answer "{1}", so a learner who picks it '
					"is right. Use a wrong one that is really different."
				).format(piece, answer)
	return None


# Words too common to point to an answer when the sentence around a blank repeats them.
COMMON_WORDS = frozenset(
	"about after also been before being does each every from have into must only other over some "
	"such than that their them then there these they this through under were what when where "
	"which while will with within without would your".split()
)


def _blank_given_away(moment) -> str | None:
	"""The answer of a fill that its own sentence or prompt points to, if it has one: a word of the
	answer said again around the blank, such as "the Quality team checks this at ___" for
	"quality audits", leaves nothing to recall."""
	moment = moment.model_dump() if isinstance(moment, BaseModel) else moment
	if moment.get("kind") != "fill":
		return None
	around = _words(re.sub(r"_{3,}", " ", moment.get("text") or "") + " " + (moment.get("prompt") or ""))
	for answer in moment.get("answers") or []:
		# A unit such as days says nothing on its own: "within ___, and replies within 10 days"
		# for "90 days" asks for the number.
		telling = _words(answer) - UNIT_WORDS
		repeated = sorted(telling & around)
		# One shared topic word, such as data in "data protection officer" beside "a data breach",
		# says little; half the answer's telling words said again gives it away.
		if repeated and 2 * len(repeated) >= len(telling):
			return _(
				'The sentence or prompt says "{0}" too, which points to the answer "{1}". Write the '
				"sentence so that nothing around a blank repeats or means its answer."
			).format(repeated[0], answer)
	return None


def _item_names_a_group(moment) -> str | None:
	"""A Group them item that says a group's own name, if it has one. "Reporting on the ISMS to top
	management" beside a "Top management" group points the learner to that group, whatever the
	right answer is."""
	moment = moment.model_dump() if isinstance(moment, BaseModel) else moment
	if moment.get("kind") != "sort":
		return None
	for bucket in moment.get("buckets") or []:
		name = " ".join(re.findall(r"[a-z]+", bucket.lower()))
		# A one word name, such as "Yes" or "IC", is too common to tell anything.
		if len(name.split()) < 2:
			continue
		for item in moment.get("items") or []:
			if re.search(rf"\b{name}\b", " ".join(re.findall(r"[a-z]+", item.get("text", "").lower()))):
				return _(
					'The item "{0}" says "{1}", the name of a group, which points the learner to it. '
					"Write each item as a case of the rule in its own words, or leave it out."
				).format(item.get("text"), bucket)
	return None


# Kept as _words gives them, with a final s taken off: business is busines there.
UNIT_WORDS = {
	word.removesuffix("s")
	for word in ("minute", "hour", "day", "week", "month", "year", "working", "business", "calendar")
}


def _words(text: str) -> set[str]:
	"""The telling words of a text, lowercased, with a plural s taken off: audits counts as audit."""
	words = (word.lower() for word in re.findall(r"[A-Za-z]+", text))
	return {word.removesuffix("s") for word in words if len(word) > 3 and word not in COMMON_WORDS}


def length_gives_away(right: str, wrong: list[str]) -> bool:
	"""The right option is so much longer than every wrong one that its length gives it away."""
	longest = max(len(option) for option in wrong)
	return len(right) > LENGTH_TELL * longest and len(right) - longest > 12


@tool
def begin_exercises(
	about_them: Annotated[
		str | None,
		"Their role and what their work looks like, in one or two plain sentences from what they "
		"told you, here or in an earlier course. Nothing about this topic, nothing they find hard, "
		"no names, not even theirs.",
	] = None,
	*,
	ctx: ToolContext,
) -> str:
	"""Record that the learner said yes to trying exercises, after you asked them. Call it once,
	right after their yes and before the first show_moment; never before you have asked. Pass
	what you learned about their role and work, so their next course does not ask again."""
	from lms.lms.ai import about_learner, learner

	frappe.cache.set_value(_agreed_key(ctx.session_id), 1, expires_in_sec=AGREED_TTL)
	# The yes counts whatever happens here: what they said about their work is only a help later,
	# and a failure to keep it must not stand between them and the first exercise.
	try:
		if lesson := learner.for_session(ctx.session_id, ctx.user, kind="lumi"):
			about_learner.remember(learner.situations_record(lesson.evidence).name, about_them)
	except Exception:
		frappe.log_error(title="Lumi could not keep what the learner said about their work")
	return _("Noted. Show one moment now, the first of them.")


@tool
def remember_situation(
	situation: Annotated[
		str, "The learner's own situation, in one plain sentence, with no names, not even theirs"
	],
	*,
	ctx: ToolContext,
) -> str:
	"""Quietly keep a situation from the learner's own work, so this lesson can build one or two
	exercises on it. The learner never hears about it: no "I'll note that", no "I've saved". Call
	it alongside your reply and carry on talking."""
	from lms.lms.ai import situations

	kept = situations.remember(_teaching_evidence(ctx), situation)
	# The reply may or may not have asked yet; telling the model it had made it start the
	# reply again in a second message, saying the same thing twice.
	return _(
		"Kept silently. Do not mention keeping it; just use it. If your reply already asked its "
		"question, end your turn now and write nothing more. If not, ask it next, carrying on "
		"from your last sentence: never repeat or rephrase what you already said. Their "
		"situations so far: {0}"
	).format(" | ".join(kept))


@tool
def judge_reply(
	idea: Annotated[int, "The key idea the reply moment checked"],
	met: Annotated[bool, "True when their words got the heart of it right, however short"],
	*,
	ctx: ToolContext,
) -> str:
	"""Record your judgement of a reply moment, so a weak reply counts against its idea the way a
	missed tap does and the final check comes back to it."""
	from lms.lms.ai.ideas import record_moment

	record_moment(_teaching_evidence(ctx), idea, met)
	return _("Recorded.")


@tool
def cover_point(
	point: Annotated[int, "The number of the point in what_counts that the learner's reply covered"],
	*,
	ctx: ToolContext,
) -> str:
	"""In a role-play: record that the learner's last reply covered one point of what_counts,
	specifically and soundly, so their page shows it. Call it silently, alongside your reply."""
	from lms.lms.ai.conversation import ALL_COVERED_NOTE
	from lms.lms.ai.conversation import cover_point as record

	content = _roleplay_content(ctx)
	if not 0 <= point < len(content.get("rubric") or []):
		return _("There is no point {0}. Use a number from what_counts.").format(point)

	covered = record(ctx.session_id, ctx.user, point)
	open_points = [i for i in range(len(content.get("rubric") or [])) if i not in covered]
	if not open_points:
		return _("Noted. {0} Never mention points or that you noted anything.").format(ALL_COVERED_NOTE)
	return _(
		"Noted. Still open: {0}. Stay in character, steer your next question to one of them, and "
		"never mention points or that you noted anything."
	).format(", ".join(str(i) for i in open_points))


def _roleplay_content(ctx: ToolContext) -> dict:
	"""The role-play this session belongs to, for its learner only."""
	from lms.lms.ai import learner

	conversation = learner.for_session(ctx.session_id, ctx.user, kind="roleplay")
	if not conversation:
		frappe.throw(_("This conversation is not a role-play."), frappe.PermissionError)
	return conversation.content


@tool
def my_key_was_wrong(
	moment: Annotated[str, "The exercise's id, the id in its MOMENT_RESULT"],
	*,
	ctx: ToolContext,
) -> str:
	"""Call this when the learner answered an exercise rightly and your own answer key was wrong.
	Their exercise then shows as right and the miss stops counting against its idea. Never call it
	to soften a real mistake of theirs."""
	from lms.lms.ai.ideas import forgive_miss

	evidence = _teaching_evidence(ctx)
	result = _moment_result(ctx.session_id, moment)
	# The page marks the exercise right unless the result starts with NOT_FIXED.
	if result is None:
		return NOT_FIXED + _(
			"No answered exercise has the id {0}, so nothing changed. Use the id in its MOMENT_RESULT."
		).format(moment)
	# Only an answer the key marked wrong: a reply exercise has no key, so its answer carries no
	# verdict, and taking back a miss for it would take back another exercise's.
	if result.get("correct") is not False:
		return NOT_FIXED + _("No answer key marked that exercise wrong, so nothing changed.")
	# The miss was counted under the idea the answer carries, so that is the one taken back; a
	# number of the tutor's own could take back another exercise's miss.
	if result.get("idea") not in (None, ""):
		forgive_miss(evidence, cint(result["idea"]), moment)
	return _("Their answer now shows as right. Do not mention fixing it; carry on with the lesson.")


@tool
def confirm_idea(
	idea: Annotated[int, "The key idea number from the brief"],
	needed_teaching: Annotated[bool, "True if you had to teach or correct it, false if they already knew it"],
	*,
	ctx: ToolContext,
) -> str:
	"""Tick off a key idea once the learner has shown they understand it, so their checklist updates."""
	from lms.lms.ai.ideas import confirm

	evidence = _teaching_evidence(ctx)
	# One idea per reply of the learner's: a reply that asks for everything to be ticked off
	# shows nothing, so it cannot confirm the whole lesson at once.
	turn = _learner_turns(ctx.session_id)
	if cint(frappe.cache.get_value(_confirmed_key(ctx.session_id))) == turn:
		return _(
			"Not confirmed: you already confirmed an idea on this reply. Check the next idea with a "
			"question or a moment, and confirm it once their answer shows it."
		)
	frappe.cache.set_value(_confirmed_key(ctx.session_id), turn, expires_in_sec=AGREED_TTL)
	left = confirm(evidence, idea, needed_teaching)
	# The checklist on the page ticks itself; saying "I'll tick that off" only interrupts.
	if left:
		return _(
			"Confirmed. Still to confirm, for you only: {0}. Never mention ticking, marking or "
			"confirming, and never tell the learner what is left or how much: go straight on to the "
			"next idea with a question or a moment."
		).format(", ".join(str(i) for i in left))
	return _(
		"All key ideas confirmed. Never mention ticking or marking them. Call finish_teaching when "
		"you are ready."
	)


def _reply_asked_key(session: str) -> str:
	return f"lms:reply-moment-asked:{session}"


def _confirm_answered(evidence: str, missing: list[dict], answers: list[dict]) -> None:
	"""Confirm the ideas whose latest exercise the learner got right: an idea left unconfirmed
	only because the tutor forgot to call confirm_idea is not taught again."""
	from lms.lms.ai.ideas import confirm

	latest = {answer.get("idea"): answer for answer in answers}
	for idea in missing:
		if (latest.get(idea["idea"]) or {}).get("correct") is True:
			confirm(evidence, idea["idea"], False)


@tool
def finish_teaching(
	summary: Annotated[str, "Two sentences: what the learner already knew and what you taught"],
	*,
	ctx: ToolContext,
) -> str:
	"""Mark the teaching done once the learner understands every key idea, so they can practise."""
	from lms.lms.ai.course_learning import finish_teaching as finish
	from lms.lms.ai.ideas import unconfirmed

	answered = _learner_turns(ctx.session_id)
	if answered < MIN_TEACHING_TURNS:
		return _(
			"Too early: the learner has answered only {0} times. Keep checking and teaching each key idea first."
		).format(answered)
	evidence = _teaching_evidence(ctx)
	answers = _answered_moments(ctx.session_id)
	_confirm_answered(evidence, unconfirmed(evidence), answers)
	if missing := unconfirmed(evidence):
		# Their last message is already on screen: a new one that teaches the idea and then tests
		# it at once hands them the answer, so the check comes with nothing taught before it.
		return _(
			"Not yet. These key ideas are not checked: {0}. Check the first of them now with one "
			"question, or one exercise if they still want exercises, from a situation like theirs. "
			"Your last message is already on screen, so never teach, sum up or announce anything "
			"before it."
		).format("; ".join(f"{idea['idea']}: {idea['heading']}" for idea in missing))
	# Asked once: a learner who said no to more exercises still finishes when it is called again.
	if (
		answers
		and not any(answer.get("kind") == "reply" for answer in answers)
		and not frappe.cache.get_value(_reply_asked_key(ctx.session_id))
	):
		frappe.cache.set_value(_reply_asked_key(ctx.session_id), 1, expires_in_sec=AGREED_TTL)
		return _(
			"Not yet. Every lesson with exercises has one reply moment, answered in their own words. "
			"Show one now on what they told you they find hard about the topic, or on the idea they "
			"found hardest, in a situation like theirs. Write no text before it: your last message "
			"is already on screen. If they said they want no more exercises, call finish_teaching "
			"again instead."
		)
	finish(evidence, summary)
	# The page shows its own "You're ready to practise" card under the last reply.
	return _(
		"Teaching marked as done. The page now shows them a card that says they are ready to "
		"practise, so do not say it. Your reply already closed the lesson: write nothing more."
	)


@tool
def submit_grade(
	evidence: Annotated[str, "The evidence name from the grading request"],
	score: Annotated[int, "Overall score from 0 to 100"],
	passed: bool,
	criteria: list[CriterionScore],
	feedback: Annotated[str, "Two short sentences to the learner: what went well, then one thing to change"],
	*,
	ctx: ToolContext,
) -> str:
	"""Record the grade for a role-play."""
	if "System Manager" not in frappe.get_roles(ctx.user):
		frappe.throw(_("Only the grading service can record grades."), frappe.PermissionError)
	from lms.lms.ai.course_learning import GRADER_TITLE, record_grade

	# The transcript is the learner's words: it must not steer the grader to someone else's result.
	if frappe.db.get_value("Flow Session", ctx.session_id, "title") != GRADER_TITLE.format(evidence):
		frappe.throw(_("This grading session is for another role-play."), frappe.PermissionError)

	record_grade(evidence, score, [c.model_dump() for c in criteria], feedback)
	return _("Grade recorded.")


MIN_ACTIVITIES = 3


# Words that name an activity's kind or position, not what it is about.
ACTIVITY_WORDS = frozenset(
	"check quiz test exam assessment knowledge final quick short lesson lessons role play roleplay "
	"scenario scenarios practice review recap wrap up module part course training session the a an "
	"of on and your my this".split()
)


def _generic_title(title: str, course_titles: tuple) -> bool:
	"""A title that says nothing beyond the activity's kind and the course's name: "POSH check",
	"Quiz", "Lesson 1". A learner can't tell from it what the activity is about."""
	course_words = {w for t in course_titles if t for w in re.findall(r"\w+", t.lower())}
	words = [w for w in re.findall(r"\w+", title.lower()) if not w.isdigit()]
	return not [w for w in words if w not in ACTIVITY_WORDS and w not in course_words]


def _missing_parts(activity) -> list[str]:
	"""What a schema cannot enforce: a scenario with exactly one right choice."""
	if activity.activity_type == "Scenario" and sum(c.correct for c in activity.choices) != 1:
		return ["exactly one correct choice"]
	return []


def _search(knowledge_base: str | None, query: str) -> list[dict]:
	if not knowledge_base:
		return []
	from frappe.flow.knowledge.retriever import retrieve

	return [
		{"source": hit["source"], "content": hit["content"]}
		for hit in retrieve(query, kbs=[knowledge_base], limit=SEARCH_LIMIT)
	]


def _goal_knowledge_base(course: str) -> str | None:
	return frappe.db.get_value("LMS Course", course, "knowledge_base")


def _builder_step(ctx: ToolContext, skill: str, counts: bool = True) -> None:
	"""The Course Builder holds every step's tools: each tool answers only its own step's session."""
	from lms.lms.ai import course_builder

	course_builder.check_step(ctx.session_id, skill, counts)


def _require_builder(course: str, user: str) -> str:
	"""Refuse anyone who does not build the course, and return its name now: a course its plan
	renamed still answers to the old name, as a suggestion asked for before the rename does."""
	from lms.lms.ai import course_plan, owner

	course = course_plan.current_name(course)
	owner.require_builder(course, user)
	return course


# Models sometimes declare a lesson done after the first reply; a lesson needs some real back-and-forth.
MIN_TEACHING_TURNS = 3

# A show_moment refused for want of the learner's yes; kept in step with useFlowChat.ts.
NOT_SHOWN = "NOT_SHOWN "
# A my_key_was_wrong for an exercise that does not exist; kept in step with useFlowChat.ts.
NOT_FIXED = "NOT_FIXED "
AGREED_TTL = 7 * 24 * 60 * 60


def _learner_turns(session: str) -> int:
	"""How many times the learner has replied, not counting the brief that opened the session."""
	from frappe.flow.lib.session import sync_with_retry

	sync_with_retry(frappe.get_doc("Flow Session", session))
	return max(frappe.db.count("Flow Session Message", {"parent": session, "role": "user"}) - 1, 0)


# A learner's answer to an exercise arrives as a message with this prefix; kept in step with
# useFlowChat.ts.
MOMENT_RESULT = "MOMENT_RESULT "


def _answered_moments(session: str) -> list[dict]:
	"""The learner's answers to this lesson's exercises, oldest first."""
	from frappe.flow.lib.session import sync_with_retry

	if not frappe.db.exists("Flow Session", session):
		return []
	sync_with_retry(frappe.get_doc("Flow Session", session))
	answers = []
	for content in frappe.get_all(
		"Flow Session Message",
		filters={"parent": session, "role": "user", "content": ("like", f"{MOMENT_RESULT}%")},
		pluck="content",
		order_by="idx asc",
	):
		# The server may add a note after the answer; the answer itself is one line of JSON.
		try:
			answer = json.loads((content or "")[len(MOMENT_RESULT) :].split("\n", 1)[0])
		except ValueError:
			continue
		if isinstance(answer, dict):
			answers.append(answer)
	return answers


def _moment_result(session: str, moment: str) -> dict | None:
	"""The learner's answer to the exercise with this id; None when no exercise with it was answered."""
	from frappe.flow.lib.session import sync_with_retry

	sync_with_retry(frappe.get_doc("Flow Session", session))
	for content in frappe.get_all(
		"Flow Session Message",
		filters={"parent": session, "role": "user", "content": ("like", f"{MOMENT_RESULT}%{moment}%")},
		pluck="content",
	):
		# The server may add a note after the answer; the answer itself is one line of JSON.
		answer = (content or "")[len(MOMENT_RESULT) :].split("\n", 1)[0]
		try:
			result = json.loads(answer)
		except ValueError:
			continue
		if isinstance(result, dict) and result.get("id") == moment:
			return result
	return None


def _teaching_evidence(ctx: ToolContext) -> str:
	"""The lesson evidence where this teaching session keeps the learner's key ideas."""
	from lms.lms.ai import learner

	conversation = learner.for_session(ctx.session_id, ctx.user, kind="lumi")
	if not conversation:
		frappe.throw(_("This conversation is not a lesson."), frappe.PermissionError)
	return conversation.evidence


def _confirmed_key(session: str) -> str:
	"""The learner reply on which the tutor last confirmed a key idea."""
	return f"lms:idea-confirmed-turn:{session}"


def _agreed_key(session: str) -> str:
	return f"lms:exercises-agreed:{session}"


def _exercises_agreed(session: str) -> bool:
	"""The learner said yes to exercises in this lesson. A lesson that already showed one, from
	before this was asked, counts as agreed."""
	if frappe.cache.get_value(_agreed_key(session)):
		return True
	shown = [
		call.get("id")
		for row in frappe.get_all(
			"Flow Session Message",
			filters={"parent": session, "role": "assistant", "tool_calls": ("like", "%show_moment%")},
			pluck="tool_calls",
		)
		for call in json.loads(row or "[]")
		if "show_moment" in (call.get("name") or call.get("function", {}).get("name") or "")
	]
	if not shown:
		return False
	results = frappe.get_all(
		"Flow Session Message",
		filters={"parent": session, "role": "tool", "tool_call_id": ("in", shown)},
		pluck="content",
	)
	return any(exercise_shown(content) for content in results)
