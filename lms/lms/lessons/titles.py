"""Naming lessons their author left untitled."""

import frappe
from frappe.utils import add_to_date, now_datetime

UNTITLED_LESSON_TITLE = "Untitled lesson"


RENAME_BATCH_LIMIT = 500


def _untitled_placeholders() -> list:
	"""Placeholder titles in every language a lesson could have been created in."""
	placeholders = {UNTITLED_LESSON_TITLE}
	langs = set(frappe.db.get_all("User", pluck="language", distinct=True))
	langs.add(frappe.db.get_default("lang"))
	for lang in (lang for lang in langs if lang):
		translated = frappe.translate.get_all_translations(lang).get(UNTITLED_LESSON_TITLE)
		if translated:
			placeholders.add(translated)
	return list(placeholders)


def rename_settled_untitled_lessons() -> None:
	"""Rename settled 'NNNN Untitled lesson' docnames to their real title (daily).

	TODO(docs): document this maintenance job at docs.frappe.io/learning.
	"""
	placeholders = _untitled_placeholders()
	day_ago = add_to_date(now_datetime(), days=-1)
	lessons = frappe.get_all(
		"Course Lesson",
		or_filters=[["name", "like", f"% {p}"] for p in placeholders],
		filters={"modified": ("<", day_ago)},
		fields=["name", "title"],
		order_by="modified asc",
		limit=RENAME_BATCH_LIMIT,
	)
	for lesson in lessons:
		prefix, _sep, title_part = lesson.name.partition(" ")
		if title_part not in placeholders:
			continue
		new_title = (lesson.title or "").strip()
		if not new_title or new_title in placeholders:
			continue
		new_name = f"{prefix} {new_title}"[:140]
		if new_name == lesson.name:
			continue
		try:
			frappe.rename_doc(
				"Course Lesson",
				lesson.name,
				new_name,
				force=True,
				rebuild_search=False,
				show_alert=False,
			)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.logger("lms").warning(
				f"Failed to rename settled untitled lesson {lesson.name}", exc_info=True
			)

	if len(lessons) == RENAME_BATCH_LIMIT:
		frappe.logger("lms").info(
			"rename_settled_untitled_lessons hit the per-run cap; remaining lessons handled next run"
		)
