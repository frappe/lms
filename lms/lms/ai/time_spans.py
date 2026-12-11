"""Lengths of time in plain words, to tell when two answers say the same."""

import re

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
