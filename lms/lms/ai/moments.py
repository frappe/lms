"""The exercises a teaching agent can show, as the arguments of show_moment."""

import re
from typing import Annotated, Literal, Self

from frappe import _
from pydantic import BaseModel, Field, model_validator

from lms.lms.ai.characters import CastKey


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
	def _buckets_exist(self) -> Self:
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
	def _one_answer_per_blank(self) -> Self:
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


def shown_result() -> str:
	return _("Shown to the learner. Your turn is over: write nothing more.")


def exercise_shown(result: str | None) -> bool:
	"""Whether a show_moment result put the exercise on screen. A refusal starts with NOT_SHOWN, and
	a call whose arguments did not fit fails with the tool's error: neither reached the learner."""
	text = (result or "").strip()
	return text.startswith("Shown to the learner.") or text == shown_result()
