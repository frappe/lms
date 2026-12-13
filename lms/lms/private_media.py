"""Private files in lessons and questions, served through a checked address."""

import json
import re
from html import escape, unescape
from urllib.parse import quote, unquote

import frappe

LESSON_PRIVATE_MEDIA_ENDPOINT = (
	"/api/method/lms.lms.doctype.course_lesson.course_lesson.serve_resource?file_url="
)


QUESTION_PRIVATE_MEDIA_ENDPOINT = (
	"/api/method/lms.lms.doctype.lms_question.lms_question.serve_question_resource?file_url="
)


def rewrite_private_media(content: str, endpoint: str | None = None) -> str:
	"""Rewrite embedded /private/files/ URLs to an access-gated serve endpoint.

	Lessons and quiz questions both keep editor uploads private; native
	/private/files/ is unreadable to LMS students, so every reader — enrolled
	member and author alike — is routed through the matching serve_* method.
	"""
	if not content:
		return content
	endpoint = endpoint or LESSON_PRIVATE_MEDIA_ENDPOINT
	return re.sub(
		r"/private/files/([^\"'\\]+)",
		lambda m: endpoint + quote(m.group(0)),
		_readable_json(content),
	)


def rewrite_private_media_links(html: str, endpoint: str) -> str:
	"""rewrite_private_media for free-form HTML. Only src and href values change, so a
	private URL shown as text cannot swallow the markup after it."""
	if not html:
		return html
	return re.sub(
		r'(\b(?:src|href)=")(/private/files/[^"]+)"',
		lambda match: f'{match.group(1)}{endpoint}{quote(unescape(match.group(2)))}"',
		html,
	)


def restore_private_media_links(html: str, endpoint: str) -> str:
	"""Undo rewrite_private_media_links, for HTML edited in place from what a reader was sent."""
	if not html:
		return html
	return re.sub(
		r'(\b(?:src|href)=")' + re.escape(endpoint) + r'([^"]+)"',
		lambda match: f'{match.group(1)}{escape(unquote(match.group(2)))}"',
		html,
	)


def _readable_json(content: str) -> str:
	"""Editor.js content saved by Python's json.dumps stores non-Latin letters as \\uXXXX
	escapes, which the URL pattern above cannot match, so a Cyrillic or Devanagari file
	name would reach the browser as a raw /private/files/ URL. Re-serialise such content
	with the letters themselves. Anything that is not a JSON document is left as it is."""
	if "\\u" not in content or content.lstrip()[:1] not in ("{", "["):
		return content
	try:
		return json.dumps(json.loads(content), ensure_ascii=False)
	except ValueError:
		return content


def is_quiz_staff(quiz: str, student_view: bool = False) -> bool:
	"""Whether the caller works on this quiz (author, its course's or batch's staff, Moderator)
	and is not viewing it as a student. Staff see every question and the answer key."""
	from lms.lms.access.assessment import can_administer_assessment

	return not student_view and can_administer_assessment("LMS Quiz", quiz)


def can_view_quiz_answers(quiz: str, show_answers: int | None = None, student_view: bool = False) -> bool:
	"""Whether the caller may receive explanations, the quiz's answer key: its staff, and
	learners of a quiz that shows answers, one checked question at a time (check_answer)."""
	return bool(show_answers) or is_quiz_staff(quiz, student_view)


def get_questions_by_name(names: list[str], *, explanations: bool = False) -> dict[str, dict]:
	"""What a quiz shows of these LMS Questions: prompt, type and options, never which
	option is correct. Explanations only when asked for. Private media goes through
	serve_question_resource. Callers check access to the quiz first."""
	from lms.lms.quizzes.question_media import QUESTION_EXPLANATION_FIELDS, QUESTION_OPTION_FIELDS

	if not names:
		return {}
	fields = ["name", "question", "type", "multiple", *QUESTION_OPTION_FIELDS]
	if explanations:
		fields += QUESTION_EXPLANATION_FIELDS
	# nosemgrep: lms-unjustified-ignore-permissions - callers check access to the quiz; no correctness field is read
	rows = frappe.get_all(
		"LMS Question", filters=[["name", "in", names]], fields=fields, ignore_permissions=True
	)
	return {row["name"]: _rewrite_question_private_media(row) for row in rows}


def _rewrite_question_private_media(row: dict) -> dict:
	"""Route private images in a quiz question through serve_question_resource.

	Mirrors get_lesson's rewrite of lesson body media: the File rows stay private,
	and every reader hits the access-gated endpoint instead of /private/files/.
	"""
	from lms.lms.quizzes.question_media import QUESTION_EXPLANATION_FIELDS, QUESTION_OPTION_FIELDS

	for field in ("question", *QUESTION_OPTION_FIELDS, *QUESTION_EXPLANATION_FIELDS):
		if row.get(field):
			row[field] = rewrite_private_media(row[field], QUESTION_PRIVATE_MEDIA_ENDPOINT)
	return row
