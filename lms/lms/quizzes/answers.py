"""The answers a quiz submission carries."""

import html
import re

import frappe
from frappe.utils import cstr, strip_html_tags


def _answer_counts(results: list, total_questions: int) -> dict:
	"""Correct, wrong and not answered, for the result screen. A blank answer counts
	as not answered, and so does a question the attempt never reached, which has no
	result row at all."""
	answered = [row for row in results if cstr(row.get("answer")).strip()]
	correct = sum(1 for row in answered if row.get("is_correct"))
	return {
		"correct": correct,
		"wrong": len(answered) - correct,
		"unanswered": max(total_questions - len(answered), 0),
	}


def _answer_list(results: list) -> list[dict]:
	"""Each answered question of the attempt as plain text, and whether it was right; a blank
	answer is neither."""
	# The quiz row's copy of the question is fetched into a Text field, which drops the
	# paragraph tags, so the text comes from the question itself.
	names = [row.get("question_name") for row in results]
	texts = dict(
		frappe.get_all(
			"LMS Question", filters={"name": ["in", names]}, fields=["name", "question"], as_list=True
		)
	)
	return [
		{
			"question": _plain_question(texts.get(row.get("question_name"), row.get("question"))),
			"correct": bool(row.get("is_correct")) if cstr(row.get("answer")).strip() else None,
		}
		for row in results
	]


# A closing block tag or a line break ends a run of words.
BLOCK_BREAK = re.compile(r"</(?:p|div|li|h[1-6]|pre|blockquote)>|<br\s*/?>", re.IGNORECASE)


def _plain_question(question: str | None) -> str:
	"""The question as one line of text, so paragraphs do not run into each other."""
	text = strip_html_tags(BLOCK_BREAK.sub(" ", cstr(question)))
	return " ".join(html.unescape(text).split())


def _attach_answer_files(file_names: list[str], submission: str) -> None:
	"""Bind a learner's inline answer images to the submission that carries them.

	A private File with no attachment is readable by its owner alone, which would hide
	the learner's evidence from the grader. Attaching defers to File.has_permission,
	and so to LMS Quiz Submission's own read rule.
	"""
	if not file_names:
		return

	File = frappe.qb.DocType("File")
	(
		frappe.qb.update(File)
		.set(File.attached_to_doctype, "LMS Quiz Submission")
		.set(File.attached_to_name, submission)
		.where(File.name.isin(file_names))
	).run()
