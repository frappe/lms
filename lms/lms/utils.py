import functools
import hashlib
import json
import mimetypes
import os
import re
import time
from datetime import date, datetime
from html import escape, unescape
from urllib.parse import quote, unquote, urlsplit
from zoneinfo import ZoneInfo

import frappe
import requests
from bs4 import BeautifulSoup, Comment
from frappe import _
from frappe.desk.doctype.dashboard_chart.dashboard_chart import get_result
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.desk.notifications import extract_mentions
from frappe.model.document import Document
from frappe.query_builder.functions import Locate
from frappe.rate_limiter import rate_limit
from frappe.utils import (
	add_months,
	add_to_date,
	cint,
	date_diff,
	escape_html,
	flt,
	fmt_money,
	format_datetime,
	get_datetime,
	get_frappe_version,
	get_fullname,
	get_system_timezone,
	get_time,
	get_url,
	getdate,
	nowtime,
	rounded,
	strip_html,
	to_timedelta,
	validate_email_address,
)
from frappe.utils.caching import request_cache, site_cache
from frappe.utils.dateutils import get_period_ending
from frappe.utils.html_utils import sanitize_html
from pypika import Case
from pypika import functions as fn

from lms.lms import telemetry
from lms.lms.doctype.lms_enrollment.lms_enrollment import (
	save_unless_enrolled,
	update_enrollment,
	update_program_progress,
)
from lms.lms.html_sanitizer import FORM_CONTROL_TAGS, sanitize_rich_text
from lms.lms.locking import locked_get_all
from lms.lms.md import find_macros
from lms.lms.pricing import get_price
from lms.lms.user_emails import get_email_address, get_user_by_email

RE_SLUG_NOTALLOWED = re.compile("[^a-z0-9]+")
LMS_ROLES = ["Moderator", "Course Creator", "Batch Evaluator", "LMS Student"]
# Roles that bypass per-record LMS authorization checks (course/batch staff + admins).
PRIVILEGED_ROLES = {"Moderator", "Course Creator", "Batch Evaluator", "System Manager"}


def get_lms_path():
	path = frappe.conf.get("lms_path") or "lms"
	return path.strip("/")


def get_lms_route(path=""):
	base = f"/{get_lms_path()}"
	if not path:
		return base
	return f"{base}/{path.lstrip('/')}"


def extend_bootinfo(bootinfo: dict):
	warn_if_lms_path_differs_from_routes()
	bootinfo["lms_path"] = get_lms_path()


@site_cache
def warn_if_lms_path_differs_from_routes():
	"""The route rules in lms/hooks.py read lms_path once, at import, so the value
	is bench-wide and a per-site override is not routed. Warns once per site and process."""
	site = frappe.local.site
	routed = get_routed_lms_path()
	if routed is None or routed == get_lms_path():
		return

	frappe.logger("lms", allow_site=True).warning(
		f"lms_path for site {site} is '{get_lms_path()}' but routes are served at '/{routed}'. "
		"lms_path is bench-wide: set it in common_site_config.json, not site_config.json, "
		"and restart the bench."
	)


def get_routed_lms_path() -> str | None:
	for rule in frappe.get_hooks("website_route_rules"):
		if rule.get("to_route") == "_lms" and "<" not in rule["from_route"]:
			return rule["from_route"].strip("/")
	return None


def resolve_text_direction(lang: str) -> str:
	"""The direction the SPA shell is served with.

	`is_rtl()` reads frappe.local.lang, which a guest gets from Accept-Language,
	while boot.lang comes from get_user_lang(), which a guest gets from System
	Settings. Passing the language in keeps the two from disagreeing.
	"""
	from frappe.utils.jinja_globals import is_rtl

	setting = frappe.db.get_single_value("LMS Settings", "text_direction")

	if setting == "Left to Right":
		return "ltr"
	if setting == "Right to Left":
		return "rtl"

	# Frappe's own answer, over the language asked about rather than the session
	# one. A hardcoded set here went stale immediately: frappe ships `ku` and
	# `ur` as RTL too, and resolves a regional code through get_parent_language,
	# so Urdu and Kurdish sites were served `<html dir="ltr">`. Its comment asks
	# for the set to be kept in sync with a JavaScript twin; a third copy in LMS
	# is the one that would drift unnoticed.
	previous = frappe.local.lang
	try:
		frappe.local.lang = lang
		return "rtl" if is_rtl() else "ltr"
	finally:
		frappe.local.lang = previous


def slugify(title: str, used_slugs: list = None):
	"""Converts title to a slug.

	If a list of used slugs is specified, it will make sure the generated slug
	is not one of them.

		>>> slugify("Hello World!")
		'hello-world'
		>>> slugify("Hello World!", ["hello-world"])
		'hello-world-2'
		>>> slugify("Hello World!", ["hello-world", "hello-world-2"])
		'hello-world-3'
	"""
	if not used_slugs:
		used_slugs = []

	slug = RE_SLUG_NOTALLOWED.sub("-", title.lower()).strip("-")
	used_slugs = set(used_slugs)

	if slug not in used_slugs:
		return slug

	count = 2
	while True:
		new_slug = f"{slug}-{count}"
		if new_slug not in used_slugs:
			return new_slug
		count = count + 1


# A course and a batch answer at different routes, but both tag staff through
# Course Instructor rows that several lookups key on `parent` alone, so the two
# never take the same name.
SLUGS_SHARED_WITH = {"LMS Course": "LMS Batch", "LMS Batch": "LMS Course"}


def generate_slug(title: str, doctype: str, reserved: frozenset[str] = frozenset()):
	slugs = set(reserved)
	for source in (doctype, SLUGS_SHARED_WITH.get(doctype)):
		if source:
			slugs |= set(frappe.get_all(source, pluck="name"))
	return slugify(title, used_slugs=slugs)


def process_user_names(first_name, last_name, full_name):
	if not first_name and full_name:
		name_parts = full_name.split()
		first_name = name_parts[0] if name_parts else "User"
		last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""

	if not full_name:
		full_name = f"{first_name} {last_name or ''}".strip()

	return first_name, last_name or "", full_name


def create_user_document(
	email, first_name, last_name, full_name, user_image=None, roles=None, ignore_permissions=False
):
	user_doc = frappe.new_doc("User")
	user_doc.email = email
	user_doc.first_name = first_name
	user_doc.last_name = last_name
	user_doc.full_name = full_name
	user_doc.user_image = user_image
	user_doc.send_welcome_email = False
	if not roles:
		roles = ["LMS Student"]
	for role in roles:
		user_doc.append("roles", {"role": role})
	user_doc.insert(ignore_permissions=ignore_permissions)
	return user_doc


def create_user(
	email,
	first_name=None,
	last_name=None,
	full_name=None,
	user_image=None,
	roles=None,
	ignore_permissions=False,
):
	validate_email_address(email, True)
	existing_user = get_user_by_email(email)
	if existing_user:
		return frappe.get_doc("User", existing_user)

	first_name, last_name, full_name = process_user_names(first_name, last_name, full_name)
	user_doc = create_user_document(
		email, first_name, last_name, full_name, user_image, roles, ignore_permissions=ignore_permissions
	)
	return user_doc


def get_membership(course: str, member: str = None):
	if not member:
		member = frappe.session.user
	if hides_own_enrollment(course, member):
		return False

	filters = {"member": member, "course": course}

	if frappe.db.exists("LMS Enrollment", filters):
		membership = frappe.db.get_value(
			"LMS Enrollment",
			filters,
			[
				"name",
				"current_lesson",
				"progress",
				"member",
				"course",
				"purchased_certificate",
				"certificate",
			],
			as_dict=True,
		)
		return membership

	return False


def get_chapters(course: str):
	"""Returns all chapters of this course."""
	if not course:
		return []
	chapters = frappe.get_all("Chapter Reference", {"parent": course}, ["idx", "chapter"], order_by="idx")
	for chapter in chapters:
		chapter_details = frappe.db.get_value(
			"Course Chapter",
			{"name": chapter.chapter},
			["name", "title"],
			as_dict=True,
		)
		chapter.update(chapter_details)
	return chapters


def get_lessons(course: str, chapter: dict = None, progress: bool = False):
	"""Returns lessons of a single chapter (when given) or all lessons of the course."""
	if chapter:
		return get_lesson_details(chapter, progress=progress)

	lessons = []
	for chapter in get_chapters(course):
		lessons += get_lesson_details(chapter, progress=progress)
	return lessons


def get_lesson_details(chapter: dict, progress: bool = False):
	lessons = []
	lesson_list = frappe.get_all(
		"Lesson Reference", {"parent": chapter.name}, ["lesson", "idx"], order_by="idx"
	)
	for row in lesson_list:
		lesson_details = frappe.db.get_value(
			"Course Lesson",
			row.lesson,
			[
				"name",
				"title",
				"include_in_preview",
				"body",
				"creation",
				"youtube",
				"quiz_id",
				"question",
				"file_type",
				"instructor_notes",
				"course",
				"chapter",
				"content",
			],
			as_dict=True,
		)
		lesson_details.number = f"{chapter.idx}-{row.idx}"
		lesson_details.icon = get_lesson_icon(lesson_details.body, lesson_details.content)

		if progress:
			lesson_details.is_complete = get_progress(lesson_details.course, lesson_details.name)

		lessons.append(lesson_details)
	return lessons


# The parts of an AI course's lessons, by their block type.
AI_LESSON_ICONS = {
	"lumi": "icon-lumi",
	"roleplay": "icon-roleplay",
	"scenario": "icon-scenario",
	"finish": "icon-finish",
}


def get_lesson_icon(body: str, content: str):
	from lms.lms.embeds import get_embed_config, is_tracked_video_block

	if content:
		config = get_embed_config()
		for block in get_editorjs_blocks(content):
			data = block.get("data") or {}
			if block.get("type") == "upload" and (data.get("file_type") or "").lower() in [
				"mp4",
				"webm",
				"ogg",
				"mov",
			]:
				return "icon-youtube"

			if is_tracked_video_block(block, config):
				return "icon-youtube"

			if block.get("type") == "quiz":
				# An AI course's check is a quiz drafted with the course.
				drafted = data.get("quiz") and frappe.db.get_value(
					"LMS Quiz", data["quiz"], "drafted_for_course"
				)
				return "icon-check" if drafted else "icon-quiz"
			if block.get("type") in AI_LESSON_ICONS:
				return AI_LESSON_ICONS[block["type"]]
			if block.get("type") == "assignment":
				return "icon-assignment"
			if block.get("type") == "program":
				return "icon-code"

		return "icon-list"

	macros = find_macros(body)
	for macro in macros:
		if macro[0] == "YouTubeVideo" or macro[0] == "Video":
			return "icon-youtube"
		elif macro[0] == "Quiz":
			return "icon-quiz"

	return "icon-list"


LESSON_PRIVATE_MEDIA_ENDPOINT = (
	"/api/method/lms.lms.doctype.course_lesson.course_lesson.serve_resource?file_url="
)
QUESTION_PRIVATE_MEDIA_ENDPOINT = (
	"/api/method/lms.lms.doctype.lms_question.lms_question.serve_question_resource?file_url="
)
DISCUSSION_PRIVATE_MEDIA_ENDPOINT = "/api/method/lms.lms.utils.serve_discussion_resource?file_url="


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


def get_instructors(doctype: str, docname: str):
	CourseInstructor = frappe.qb.DocType("Course Instructor")
	User = frappe.qb.DocType("User")

	instructor_details = (
		frappe.qb.from_(CourseInstructor)
		.join(User)
		.on(User.name == CourseInstructor.instructor)
		.select(User.name, User.username, User.full_name, User.user_image, User.first_name, User.bio)
		.where(CourseInstructor.parent == docname)
		.where(CourseInstructor.parenttype == doctype)
		.orderby(CourseInstructor.idx)
	).run(as_dict=True)

	return instructor_details


def get_public_instructors(doctype: str, docname: str) -> list:
	"""Instructors without their emails; guests also get no bio, in the same shape."""
	instructors = hide_user_emails(get_instructors(doctype, docname), "name")
	if frappe.session.user == "Guest":
		for instructor in instructors:
			instructor.bio = None
	return instructors


def hide_user_emails(rows: list, *fields: str) -> list:
	"""Drop each of `fields` that names another user by ID or email, whatever the
	caller's roles; the caller keeps their own."""
	own = {frappe.session.user, get_email_address()}
	for row in rows:
		for field in fields:
			if row.get(field) not in own:
				row.pop(field, None)
	return rows


def resolve_user(user_or_username: str) -> str | None:
	"""The User name for a User name or a username, so callers can identify people
	without holding their email."""
	if frappe.db.exists("User", user_or_username):
		return user_or_username
	return frappe.db.get_value("User", {"username": user_or_username}, "name")


def get_average_rating(course: str):
	ratings = [review.rating for review in _course_reviews(course)]
	if not len(ratings):
		return None
	return sum(ratings) / len(ratings)


def guest_access_allowed():
	allow_guest_access = frappe.get_cached_value("LMS Settings", None, "allow_guest_access")
	if frappe.session.user == "Guest" and not allow_guest_access:
		return False
	return True


def guest_access_required(empty):
	"""Serve guests only when the site allows guest access; otherwise return `empty()`, such as
	list or int, so the caller gets an empty result of the usual type."""

	def decorator(fn):
		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			if not guest_access_allowed():
				return empty()
			return fn(*args, **kwargs)

		return wrapper

	return decorator


def answers_as_student(doctype: str):
	"""The endpoint's `student_view` ("enrolled" or "not-enrolled") answers an author of the
	record named by its first argument as a plain student would be."""

	def decorator(fn):
		first = fn.__code__.co_varnames[0]

		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			from lms.lms.student_view import answer_as_student

			name = args[0] if args else kwargs.get(first)
			if not isinstance(name, str):
				return fn(*args, **kwargs)
			with answer_as_student(doctype, name, kwargs.get("student_view")):
				return fn(*args, **kwargs)

		return wrapper

	return decorator


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; the endpoint gates itself (guests get [] unless guest access is on and the course is published). Flagged only because semgrep ci re-scans the whole function when its body changes.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_reviews(course: str):
	from lms.lms.permissions import can_author_course

	is_course_published = frappe.db.get_value("LMS Course", course, "published")
	if not is_course_published and not can_author_course(course) and not get_membership(course):
		return []

	return hide_user_emails(_course_reviews(course), "owner")


def _course_reviews(course: str) -> list:
	"""Every review row, ungated: the nightly statistics job averages courses whose
	page nobody may open."""
	reviews = frappe.get_all(
		"LMS Course Review",
		{"course": course},
		["name", "review", "rating", "owner", "creation"],
		order_by="creation desc",
	)

	out_of_ratings = frappe.db.get_all(
		"DocField", {"parent": "LMS Course Review", "fieldtype": "Rating"}, ["options"]
	)
	out_of_ratings = (len(out_of_ratings) and out_of_ratings[0].options) or 5
	for review in reviews:
		review.rating = (review.rating or 0) * out_of_ratings
		review.owner_details = frappe.db.get_value(
			"User", review.owner, ["username", "full_name", "user_image"], as_dict=True
		)

	return reviews


def get_lesson_index(lesson_name: str) -> str:
	"""Returns the {chapter_index}.{lesson_index} for the lesson."""
	lesson = frappe.db.get_value("Lesson Reference", {"lesson": lesson_name}, ["idx", "parent"], as_dict=True)
	if not lesson:
		return "1-1"

	chapter = frappe.db.get_value("Chapter Reference", {"chapter": lesson.parent}, ["idx"], as_dict=True)
	if not chapter:
		return "1-1"

	return f"{chapter.idx}-{lesson.idx}"


def get_lesson_url(course: str, lesson_number: str):
	if not lesson_number:
		return
	return get_lms_route(f"courses/{course}/learn/{lesson_number}")


def get_progress(course: str, lesson: str, member: str = None):
	if not member:
		member = frappe.session.user
	if hides_own_enrollment(course, member):
		return None

	return frappe.db.exists(
		"LMS Course Progress",
		{"course": course, "member": member, "lesson": lesson, "status": "Complete"},
		["status"],
	)


def get_course_progress(course: str, member: str = None, for_update: bool = False):
	"""Returns the course progress of the session user. Pass for_update when the result is
	written back, so the count sees lessons other requests completed meanwhile."""
	chapters = frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter")
	if not chapters:
		return 0
	lessons = frappe.get_all("Lesson Reference", {"parent": ("in", chapters)}, pluck="lesson")
	if not lessons:
		return 0
	member = member or frappe.session.user
	if for_update:
		completed_lessons = count_completed_lessons_locked(course, member, lessons)
	else:
		completed_lessons = frappe.db.count(
			"LMS Course Progress",
			{"course": course, "member": member, "status": "Complete", "lesson": ("in", lessons)},
		)
	precision = cint(frappe.db.get_default("float_precision")) or 3
	return flt(min(completed_lessons / len(lessons) * 100, 100), precision)


def count_completed_lessons_locked(course: str, member: str, lessons: list[str]) -> int:
	# Locked through the (member, course) index, so a recount locks only this
	# enrolment's rows: two learners in one course, or one learner in two courses,
	# lock disjoint ranges and cannot deadlock.
	rows = locked_get_all("LMS Course Progress", {"member": member, "course": course}, ["lesson", "status"])
	outline = set(lessons)
	return sum(1 for row in rows if row.lesson in outline and row.status == "Complete")


def is_instructor(course: str) -> bool:
	instructors = get_instructors("LMS Course", course)
	for instructor in instructors:
		if instructor.name == frappe.session.user:
			return True
	return False


def has_course_instructor_role(member: str = None):
	return frappe.db.get_value(
		"Has Role",
		{"parent": member or frappe.session.user, "role": "Course Creator"},
		"name",
	)


def has_moderator_role(member: str = None):
	return frappe.db.get_value(
		"Has Role",
		{"parent": member or frappe.session.user, "role": "Moderator"},
		"name",
	)


def moderators_among(members) -> set[str]:
	"""has_moderator_role for a whole set of accounts, in one query.

	Callers that judge a list of third parties (serve_resource weighs one per File row
	sharing a url) would otherwise put a query inside their loop.
	"""
	members = {member for member in members or [] if member}
	if not members:
		return set()

	return set(
		frappe.db.get_all(
			"Has Role",
			filters={"parent": ("in", list(members)), "role": "Moderator"},
			pluck="parent",
		)
	)


def has_evaluator_role(member: str = None):
	return frappe.db.get_value(
		"Has Role",
		{"parent": member or frappe.session.user, "role": "Batch Evaluator"},
		"name",
	)


def has_student_role(member: str = None):
	return frappe.db.get_value(
		"Has Role",
		{"parent": member or frappe.session.user, "role": "LMS Student"},
		"name",
	)


def get_courses_under_review():
	return frappe.get_all(
		"LMS Course",
		{"status": "Under Review"},
		[
			"name",
			"upcoming",
			"title",
			"short_introduction",
			"image",
			"paid_course",
			"course_price",
			"currency",
			"status",
			"published",
		],
	)


def validate_image(path: str) -> str:
	"""Make the session user's own uploaded image public; leave any other file private."""
	from lms.lms.uploads import is_learner_only, is_picture, take_name_free_in_both_folders

	if not path or "/private" not in path:
		return path

	own_files = frappe.get_all(
		"File",
		filters={"file_url": path, "owner": frappe.session.user},
		fields=["name", "file_url", "file_name"],
	)
	own_file = next(
		(
			row.name
			for row in own_files
			if row.file_url == path
			and (mimetypes.guess_type(row.file_name or path)[0] or "").startswith("image/")
		),
		None,
	)
	if not own_file:
		return path

	file = frappe.get_doc("File", own_file)
	# A row can name a file on another site; there is no stored file to move then.
	if file.is_remote_file:
		return path
	# A learner's file becomes public only when its content is a picture too.
	if is_learner_only() and not is_picture(file):
		return path

	# Saved, not set_value: the save is what moves the file to the public folder.
	file.is_private = 0
	# A learner's file stays private without this: see keep_learner_upload_private.
	file.flags.shown_to_everyone = True
	renamed = take_name_free_in_both_folders(file)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own upload
	file.save(ignore_permissions=True)
	if renamed:
		# After the save, so it runs after Frappe has moved the file back to the private folder.
		frappe.db.after_rollback.add(lambda: restore_file_name(*renamed))
	return file.file_url


def restore_file_name(new_path: str, old_path: str) -> None:
	"""A rollback brings back the row with the file's old name, so the file gets it back too."""
	if os.path.exists(new_path) and not os.path.exists(old_path):
		os.rename(new_path, old_path)


def get_attachable_files(file_urls: list[str], doc: Document, user: str) -> dict[str, "frappe._dict"]:
	"""Each URL in `file_urls` mapped to the File row `user` may attach to `doc`, one query for all of them.

	Eligible: attached to `doc` already, or unattached, owned by `user`, and `user` isn't Guest — that
	owner match already implies read access (file.has_permission), so no per-row query is needed.
	"""
	urls = list(dict.fromkeys(file_urls))
	if not urls:
		return {}

	rows = frappe.get_all(
		"File",
		filters={"file_url": ["in", urls]},
		fields=["name", "file_url", "attached_to_doctype", "attached_to_name", "owner"],
	)

	resolved = {}
	for file_url in urls:
		# tabFile.file_url is case-insensitive, so the "in" filter can return rows for a
		# different URL than the one requested; the exact match here is what decides.
		candidates = [row for row in rows if row.file_url == file_url]

		attached = next(
			(
				row
				for row in candidates
				if row.attached_to_doctype == doc.doctype and row.attached_to_name == doc.name
			),
			None,
		)
		if attached:
			resolved[file_url] = attached
			continue

		candidate = next(
			(
				row
				for row in candidates
				if not row.attached_to_doctype
				and not row.attached_to_name
				and row.owner == user
				and user != "Guest"
			),
			None,
		)
		if candidate:
			resolved[file_url] = candidate

	return resolved


def get_attachable_file(file_url: str, doc: Document, user: str) -> "frappe._dict | None":
	"""The File row at exactly `file_url` that `user` may attach to `doc`."""
	return get_attachable_files([file_url], doc, user).get(file_url)


def validate_attachable_file(doc: Document, fieldname: str) -> None:
	"""Reject a private file URL in `fieldname` that the session user did not upload for `doc`."""
	file_url = doc.get(fieldname)
	if not (file_url or "").startswith("/private/") or not doc.has_value_changed(fieldname):
		return
	if not get_attachable_file(file_url, doc, frappe.session.user):
		frappe.throw(
			_("Please upload the file for {0} again. Only a file you uploaded can be attached.").format(
				_(doc.meta.get_label(fieldname))
			),
			frappe.PermissionError,
		)


MAX_MENTIONS_PER_REPLY = 10


def handle_notifications(doc: Document, method: str):
	topic = frappe.db.get_value(
		"Discussion Topic",
		doc.topic,
		["reference_doctype", "reference_docname", "owner", "title"],
		as_dict=1,
	)
	if topic.reference_doctype not in ["Course Lesson", "LMS Batch"]:
		return
	create_notification_log(doc, topic)
	notify_mentions_on_portal(doc, topic)
	notify_mentions_via_email(doc, topic)


def get_course_details_for_notification(topic: dict):
	users = []
	course = frappe.db.get_value("Course Lesson", topic.reference_docname, "course")
	course_title = frappe.db.get_value("LMS Course", course, "title")
	instructors = frappe.db.get_all(
		"Course Instructor", {"parent": course, "parenttype": "LMS Course"}, pluck="instructor"
	)

	# Whoever asked may have left the course since.
	if is_topic_participant(topic.owner, topic):
		users.append(topic.owner)
	users += instructors

	# Titles are stored as typed; the subject is rendered as HTML.
	subject = _("New reply on the topic {0} in course {1}").format(escape_html(topic.title), course_title)
	link = get_lesson_url(course, get_lesson_index(topic.reference_docname))

	return subject, link, users


def get_batch_details_for_notification(topic: dict):
	from lms.lms.student_view import batch_learners

	users = []
	batch_title = frappe.db.get_value("LMS Batch", topic.reference_docname, "title")
	subject = _("New comment in batch {0}").format(batch_title)
	link = get_lms_route(f"batches/{topic.reference_docname}#discussions")
	instructors = frappe.db.get_all(
		"Course Instructor",
		{"parenttype": "LMS Batch", "parent": topic.reference_docname},
		pluck="instructor",
	)
	students = frappe.db.get_all(
		"LMS Batch Enrollment", filters=batch_learners(topic.reference_docname), pluck="member"
	)
	users += instructors
	users += students
	return subject, link, users


def create_notification_log(doc: Document, topic: dict):
	if topic.reference_doctype == "Course Lesson":
		subject, link, users = get_course_details_for_notification(topic)
	else:
		subject, link, users = get_batch_details_for_notification(topic)

	if doc.owner in users:
		users.remove(doc.owner)

	notification = frappe._dict(
		{
			"subject": subject,
			"email_content": doc.reply,
			"document_type": topic.reference_doctype,
			"document_name": topic.reference_docname,
			"from_user": doc.owner,
			"type": "Alert",
			"link": link,
		}
	)

	make_notification_logs(notification, users)


def mentioned_users(html: str) -> list[str]:
	"""The Users behind a reply's mentions. The editor stores usernames; replies
	written before it did hold login emails, which resolve_user takes as well."""
	users = []
	for mention in extract_mentions(html):
		user = resolve_user(mention)
		if user and user not in users:
			users.append(user)
	return users


def notify_mentions_on_portal(doc: Document, topic: dict):
	mentions = get_mention_recipients(doc, topic)
	if not mentions:
		return

	from_user_name = get_fullname(doc.owner)

	if topic.reference_doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", topic.reference_docname, "course")
		subject = _("{0} mentioned you in a comment in {1}").format(
			frappe.bold(from_user_name), frappe.bold(escape_html(topic.title))
		)
		link = get_lesson_url(course, get_lesson_index(topic.reference_docname))
	else:
		batch_title = frappe.db.get_value("LMS Batch", topic.reference_docname, "title")
		subject = _("{0} mentioned you in a comment in {1}").format(
			frappe.bold(from_user_name), frappe.bold(batch_title)
		)
		link = get_lms_route(f"batches/{topic.reference_docname}#discussions")

	for user in mentions:
		notification = frappe._dict(
			{
				"subject": subject,
				"email_content": doc.reply,
				"document_type": topic.reference_doctype,
				"document_name": topic.reference_docname,
				"for_user": user,
				"from_user": doc.owner,
				"type": "Mention",
				"link": link,
			}
		)
		make_notification_logs(notification, user)


def notify_mentions_via_email(doc: Document, topic: dict):
	outgoing_email_account = frappe.get_cached_value(
		"Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "name"
	)
	if not outgoing_email_account or not frappe.conf.get("mail_login"):
		return

	mentions = get_mention_recipients(doc, topic)
	if not mentions:
		return

	sender_fullname = get_fullname(doc.owner)
	recipients = [
		frappe.db.get_value(
			"User",
			{"enabled": 1, "name": name},
			"email",
		)
		for name in mentions
	]
	subject = _("{0} mentioned you in a comment").format(sender_fullname)
	template = "mention_template"

	if topic.reference_doctype == "LMS Batch":
		link = f"/batches/{topic.reference_docname}#discussions"
	if topic.reference_doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", topic.reference_docname, "course")
		lesson_index = get_lesson_index(topic.reference_docname)
		link = get_lesson_url(course, lesson_index)

	args = {
		"sender": sender_fullname,
		"content": doc.reply,
		"link": link,
	}

	for recipient in recipients:
		frappe.sendmail(
			recipients=recipient,
			subject=subject,
			template=template,
			args=args,
			header=[subject, "green"],
			retry=3,
		)


def get_mention_recipients(doc: Document, topic: dict) -> list[str]:
	mentions = mentioned_users(doc.reply)[:MAX_MENTIONS_PER_REPLY]
	if not mentions:
		return []
	users = frappe.get_all(
		"User", {"name": ("in", mentions), "enabled": 1, "allowed_in_mentions": 1}, pluck="name"
	)
	return [user for user in users if is_topic_participant(user, topic)]


def is_topic_participant(user: str, topic: dict) -> bool:
	from lms.lms.permissions import can_author_batch, can_author_course

	if topic.reference_doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", topic.reference_docname, "course")
		return bool(
			frappe.db.exists("LMS Enrollment", {"course": course, "member": user})
			or can_author_course(course, user=user)
		)
	batch = topic.reference_docname
	return bool(
		frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": user})
		or can_author_batch(batch, user=user)
	)


def get_lesson_count(course: str) -> int:
	chapter_references = frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter")
	if not chapter_references:
		return 0
	return frappe.db.count("Lesson Reference", {"parent": ("in", chapter_references)})


STATISTICS_CHARTS = ("New Signups", "Course Enrollments", "Certification")
CHART_TIMEGRAINS = ("Daily", "Weekly", "Monthly", "Quarterly", "Yearly")
MAX_CHART_PERIODS = 366


# nosemgrep: security.guest-whitelisted-method - pre-existing grant; this branch narrows it to the Statistics charts. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_chart_data(
	chart_name: str,
	timegrain: str = "Daily",
	from_date: str = None,
	to_date: str = None,
):
	if not isinstance(chart_name, str) or chart_name not in STATISTICS_CHARTS:
		frappe.throw(_("This chart is not available."), frappe.PermissionError)

	if timegrain not in CHART_TIMEGRAINS:
		frappe.throw(_("Show the chart by day, week, month, quarter or year."))

	try:
		chart = frappe.get_doc("Dashboard Chart", chart_name)
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		frappe.throw(_("This chart is not available."), frappe.PermissionError)

	if not chart.is_public and not frappe.has_permission("Dashboard Chart", "read", doc=chart):
		frappe.throw(_("This chart is not available."), frappe.PermissionError)

	from_date, to_date = get_chart_date_range(from_date, to_date, timegrain)
	doctype = chart.document_type
	datefield = chart.based_on
	value_field = chart.value_based_on or "1"

	data = get_chart_details(doctype, datefield, value_field, chart, from_date, to_date)
	result = get_result(data, timegrain, from_date, to_date, chart.chart_type)
	data = []
	for row in result:
		data.append(
			{
				"date": row[0],
				"count": row[1],
			}
		)
	return data


def get_chart_date_range(from_date: str, to_date: str, timegrain: str = "Daily"):
	if not from_date:
		from_date = add_months(getdate(), -1)
	if not to_date:
		to_date = getdate()

	from_date = get_datetime(from_date).strftime("%Y-%m-%d")
	to_date = get_datetime(to_date)

	days = date_diff(to_date, from_date)
	if days < 0:
		frappe.throw(_("Choose an end date on or after the start date."))
	# Each period in the range becomes a row, so a wide range means a slow, large response.
	if count_chart_periods(from_date, to_date, timegrain) > MAX_CHART_PERIODS:
		frappe.throw(_("Choose a shorter date range, or show the chart by a longer period."))

	return from_date, to_date


def count_chart_periods(from_date, to_date, timegrain: str) -> int:
	"""The rows frappe's get_result makes for this range: one per period end, from the period
	holding from_date to the one holding to_date."""
	start = get_period_ending(from_date, timegrain)
	end = get_period_ending(to_date, timegrain)
	if timegrain in ("Daily", "Weekly"):
		return (end - start).days // (1 if timegrain == "Daily" else 7) + 1
	months = (end.year - start.year) * 12 + end.month - start.month
	return months // {"Monthly": 1, "Quarterly": 3, "Yearly": 12}[timegrain] + 1


def get_chart_filters(doctype: str, chart: object, datefield: str, from_date: str, to_date: str):
	version = get_frappe_version()
	if version.startswith("15.") or version.startswith("14."):
		filters = [([chart.document_type, "docstatus", "<", 2, False])]
		filters = filters + json.loads(chart.filters_json)
		filters.append([doctype, datefield, ">=", from_date, False])
		filters.append([doctype, datefield, "<=", to_date, False])
	else:
		filters = [([chart.document_type, "docstatus", "<", 2])]
		filters = filters + json.loads(chart.filters_json)
		filters.append([doctype, datefield, ">=", from_date])
		filters.append([doctype, datefield, "<=", to_date])

	return filters


def get_chart_details(
	doctype: str, datefield: str, value_field: str, chart: object, from_date: str, to_date: str
):
	filters = get_chart_filters(doctype, chart, datefield, from_date, to_date)
	version = get_frappe_version()
	if version.startswith("15.") or version.startswith("14."):
		return frappe.db.get_all(
			doctype,
			fields=[f"{datefield} as _unit", f"SUM({value_field})", "COUNT(*)"],
			filters=filters,
			group_by="_unit",
			order_by="_unit asc",
			as_list=True,
		)
	else:
		return frappe.db.get_all(
			doctype,
			fields=[datefield, {"SUM": value_field}, {"COUNT": "*"}],
			filters=filters,
			group_by=datefield,
			order_by=datefield,
			as_list=True,
		)


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_course_completion_data():
	all_membership = frappe.db.count("LMS Enrollment")
	completed = frappe.db.count("LMS Enrollment", {"progress": ["like", "%100%"]})

	return [
		{"label": "Completed", "value": completed},
		{"label": "In Progress", "value": all_membership - completed},
	]


def get_evaluator(course: str, batch: str = None):
	evaluator = None
	if batch:
		evaluator = frappe.db.get_value(
			"Batch Course",
			{"parent": batch, "course": course},
			"evaluator",
		)
	else:
		evaluator = frappe.db.get_value("LMS Course", course, "evaluator")
	return evaluator


def get_zone(timezone: str) -> ZoneInfo | None:
	"""None for anything that is not an IANA zone name.

	Every timezone in LMS is a free-text `Data` field. New records hold a name
	picked from `get_country_timezone_info` ("Asia/Kolkata"), older rows predate
	that control and can hold anything ("IST (GMT+5:30)").
	"""
	if not timezone:
		return None

	try:
		return ZoneInfo(timezone)
	except (KeyError, ValueError):
		return None


def get_evaluation_display_timezone(course: str = None, batch: str = None) -> str:
	"""The zone evaluation slots are *shown* in. Never the zone they are stored in.

	Slots are authored and stored in the system timezone. `nowtime()`
	comparisons and the naive datetime handed to Google Calendar all depend on
	that. The batch declares the zone its cohort works in, so that is what a
	learner books against; a direct-evaluation course has no batch, and falls
	back to its own timezone, which is mandatory for an evaluation.
	"""
	if batch:
		timezone = frappe.db.get_value("LMS Batch", batch, "timezone")
		if timezone:
			return timezone

	if course:
		# Only when evaluation is set: the field `depends_on` it, so an
		# unset course can be carrying a stale value from a toggle.
		settings = frappe.db.get_value("LMS Course", course, ["evaluation", "timezone"], as_dict=True)
		if settings and settings.evaluation and settings.timezone:
			return settings.timezone

	return get_system_timezone()


def convert_from_system_timezone(date, time, timezone: str) -> tuple:
	"""Move a system-time wall clock into `timezone`. Returns (date, time).

	The date comes back because conversion rolls over: an evaluator's Monday
	09:00 in Asia/Kolkata is Sunday 20:30 in America/Los_Angeles.

	A zone name we cannot resolve is legacy free text with no offset to convert
	against, so the wall clock is returned untouched: labelled, not moved.
	"""
	zone = get_zone(timezone)
	system = get_zone(get_system_timezone())
	if not zone or not system or zone.key == system.key:
		return getdate(date), get_time(time)

	moment = datetime.combine(getdate(date), get_time(time), tzinfo=system).astimezone(zone)
	return moment.date(), moment.time()


def format_timezone(timezone: str, at=None) -> str:
	""" "Asia/Kolkata" -> "Asia/Kolkata (GMT+5:30)".

	`at` is the instant to read the offset at: a date, a datetime, or None for
	now. It matters because the offset shifts across DST, and the slot picker
	spans 60 days.

	Mirrors frontend/src/utils/timezone.ts so an email reads the same as the
	screen it was booked from. Values that are not IANA zone names are echoed:
	they already read as a timezone to a human, and there is no safe way to
	parse them back into one.
	"""
	if not timezone:
		return ""

	zone = get_zone(timezone)
	if not zone:
		return timezone

	moment = get_datetime(at).replace(tzinfo=zone) if at else datetime.now(zone)
	total_minutes = int(moment.utcoffset().total_seconds() // 60)
	hours, minutes = divmod(abs(total_minutes), 60)
	sign = "+" if total_minutes >= 0 else "-"
	return f"{timezone} (GMT{sign}{hours}:{minutes:02d})"


MAX_INLINE_IMAGES = 10
MAX_INLINE_IMAGE_BYTES = 5 * 1024 * 1024


def has_message(html: str | None) -> bool:
	"""An image on its own is a message.

	The editor uploads a pasted screenshot as a file and leaves the body around
	it empty, so strip_html returns "" for the one thing a contact-us mail most
	often carries.
	"""
	if not html:
		return False

	if strip_html(html).replace("\xa0", " ").replace("&nbsp;", " ").strip():
		return True

	return bool(BeautifulSoup(html, "html.parser").find(["img", "video"]))


def prepare_inline_images(html: str | None) -> tuple[str, list[dict]]:
	"""Rewrite site images to `embed` and return their bytes alongside.

	frappe turns `<img embed="...">` into a real inline attachment carrying a
	Content-Id (email_body.replace_filename_with_cid), which is the only way a
	private file reaches an external recipient: a /private/files/ URL in an
	email is served to nobody.

	The bytes travel with the message instead of being re-read from a path at
	send time. set_part_html prefers what the caller supplies, and letting
	frappe resolve the path itself means trusting a string the client sent:
	get_filecontent_from_path has no permission check of its own, and matching
	that string against the database first does not help, because
	tabFile.file_url is utf8mb4_unicode_ci while the filesystem is
	case-sensitive. So `/private/files/Offer.pdf`, which the sender uploaded,
	matches the row for `/private/files/offer.pdf`, which they cannot read.
	Here the row decides: its own file_url goes into `embed`, and its own
	content is what travels.
	"""
	if not html:
		return "", []

	soup = BeautifulSoup(html, "html.parser")
	# to_markdown turns a comment into visible text in the plaintext part.
	for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
		comment.extract()

	candidate_tags = []
	for tag in soup.find_all(["img", "video"]):
		src = tag.get("src")
		if isinstance(src, str) and src.startswith(("/files/", "/private/files/")):
			candidate_tags.append((tag, src))

	# One query (plus one permission check per candidate row) for every image in
	# the message, instead of one query per tag: a message with several embeds
	# was otherwise a query per embed.
	files_by_url = get_readable_files([src for _tag, src in candidate_tags])

	inline_images = []
	total_bytes = 0

	for tag, src in candidate_tags:
		file = files_by_url.get(src)
		if not file:
			continue

		if len(inline_images) >= MAX_INLINE_IMAGES:
			frappe.throw(
				_("An email can carry at most {0} images. Please send the rest separately.").format(
					MAX_INLINE_IMAGES
				)
			)

		# Checked against the File row's own recorded size before reading the
		# content, so a file that alone blows the budget is rejected without
		# loading it into memory first.
		if file.file_size and total_bytes + file.file_size > MAX_INLINE_IMAGE_BYTES:
			frappe.throw(
				_("These images come to more than {0} MB. Please send smaller ones.").format(
					MAX_INLINE_IMAGE_BYTES // (1024 * 1024)
				)
			)

		content = read_file_bytes(file)
		total_bytes += len(content)
		if total_bytes > MAX_INLINE_IMAGE_BYTES:
			frappe.throw(
				_("These images come to more than {0} MB. Please send smaller ones.").format(
					MAX_INLINE_IMAGE_BYTES // (1024 * 1024)
				)
			)

		tag["embed"] = file.file_url
		del tag["src"]
		inline_images.append({"filename": file.file_url, "filecontent": content})

	return str(soup), inline_images


def read_file_bytes(file: Document) -> bytes:
	"""The file's bytes as stored. File.get_content on version-16 returns most images and
	PDFs as str, because it tries windows-1250 on any content that is not UTF-8."""
	file.validate_file_path()
	# nosemgrep: frappe-security-file-traversal - validate_file_path keeps the path inside the site's files folders
	with open(file.get_full_path(), "rb") as f:
		return f.read()


def get_readable_files(file_urls: list[str]) -> dict:
	"""The File each URL in `file_urls` resolves to, keyed by that exact URL.

	One query covers every URL. tabFile.file_url is case-insensitive, so a
	caller's string can match more than one row; permission decides between
	them, not which one the database happens to return first.
	"""
	if not file_urls:
		return {}

	candidates = frappe.get_all("File", filters={"file_url": ["in", file_urls]}, fields=["name", "file_url"])
	names_by_lower_url = {}
	for row in candidates:
		names_by_lower_url.setdefault(row.file_url.lower(), []).append(row.name)

	resolved = {}
	for file_url in file_urls:
		if file_url in resolved:
			continue
		for name in names_by_lower_url.get(file_url.lower(), []):
			# has_permission(doc=name) would refetch the row internally to
			# evaluate it; fetch once and pass the doc so a match costs one
			# read, not two.
			candidate = frappe.get_doc("File", name)
			if frappe.has_permission("File", ptype="read", doc=candidate):
				resolved[file_url] = candidate
				break

	return resolved


def attach_file_to_doc(file_url: str, doctype: str, docname: str) -> None:
	"""Point a File row at `docname` so the stored copy renders.

	File.has_permission grants a private file to its owner, an explicit share,
	or whoever can read the document it is attached to. An editor upload is
	attached to nothing, so without this the image in a saved Communication is
	broken for every reader but the sender. Mirrors Helpdesk's
	HDTicket.attach_file_with_doc.
	"""
	# Lock the row this file is attaching to before the check below, or two
	# concurrent callers can both see "no File row yet" and both insert one.
	# Same shape as the batch and course locks elsewhere in this file.
	frappe.db.get_value(doctype, docname, "name", for_update=True)

	filters = {
		"file_url": file_url,
		"attached_to_doctype": doctype,
		"attached_to_name": docname,
	}
	if frappe.db.exists("File", filters):
		return

	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_url": file_url,
			"is_private": 1 if file_url.startswith("/private/") else 0,
			**filters,
		}
	)
	# Without it version-16 re-reads the image as text and writes a copy under a new url.
	file.flags.copy_from_existing_file = True
	# A student cannot create a File row against a Communication they do not own.
	# nosemgrep: lms-unjustified-ignore-permissions - prepare_inline_images already checked has_permission on this file
	file.insert(ignore_permissions=True)


def get_billing_country(country: str | None = None) -> str | None:
	"""The country a price and its tax are both worked out for: the one given, else
	the buyer's latest billing address, else their profile, else their location."""
	if country:
		return country

	address_country = frappe.get_all(
		"Address",
		filters={"email_id": get_email_address()},
		pluck="country",
		order_by="creation desc",
		limit=1,
	)
	return (
		(address_country[0] if address_country else None)
		or frappe.db.get_value("User", frappe.session.user, "country")
		or get_country_code()
	)


def apply_gst(amount: float, country: str = None) -> tuple:
	gst_applied = 0
	apply_gst = frappe.db.get_single_value("LMS Settings", "apply_gst")

	country = get_billing_country(country)

	if apply_gst and country == "India":
		gst_applied = amount * 0.18
		amount += gst_applied

	return amount, gst_applied


SELF_SCOPED_FILTERS = ("created", "enrolled")


def can_list_unpublished(user: str = None) -> bool:
	"""Whether a caller may see draft rows in a list that is not self-scoped."""
	user = user or frappe.session.user
	if user == "Guest":
		return False
	return bool(has_moderator_role(user)) or "System Manager" in frappe.get_roles(user)


def is_self_scoped(filters: dict) -> bool:
	"""True when the list is already narrowed to rows that belong to the caller.

	`created` and `enrolled` are resolved into a `name in (...)` over the caller's
	own courses / enrolments, so a draft reached through them is one the caller
	authored or is already inside.
	"""
	return any(filters.get(key) for key in SELF_SCOPED_FILTERS)


def restrict_to_published(filters: dict, self_scoped: bool) -> None:
	"""Pin `published` for callers not entitled to drafts, in place.

	The course and batch lists are whitelisted with allow_guest and hand
	caller-supplied filters straight to the query, so `{"published": 0}` used to
	return every unpublished row to anyone who asked. The caller's value is
	overwritten, not defaulted: it is the value being abused.
	"""
	if self_scoped or can_list_unpublished():
		return
	filters["published"] = 1


# The fields each course and batch list filters on, plus the pseudo-filters the
# update_*_filters helpers turn into real ones. Anything else, a dotted key
# into a linked record included, is refused.
COURSE_LIST_FILTERS = frozenset(
	{
		"title",
		"category",
		"certification",
		"enrolled",
		"created",
		"live",
		"published",
		"published_on",
		"upcoming",
		"paid_course",
		"rating",
	}
)
COURSE_LIST_ORDERS = frozenset({"enrollments desc", "rating desc", "published_on desc", "title asc"})
BATCH_LIST_FILTERS = frozenset(
	{
		"title",
		"category",
		"certification",
		"enrolled",
		"created",
		"start_date",
		"end_date",
		"published",
		"paid_batch",
		"medium",
	}
)
BATCH_LIST_ORDERS = frozenset({"start_date", "start_date asc", "start_date desc"})
LIST_FILTER_OPERATORS = frozenset({"=", "!=", "<", "<=", ">", ">=", "like", "not like", "is"})
LIST_FILTER_SET_OPERATORS = frozenset({"in", "not in"})


def check_list_filters(filters: dict | None, allowed: frozenset) -> dict:
	"""Filters for a list open to guests, limited to the fields that list offers."""
	filters = filters or {}
	if not isinstance(filters, dict):
		frappe.throw(_("Filters must be given as field and value pairs."))
	for field, value in filters.items():
		if field not in allowed:
			frappe.throw(
				_("{0} is not a filter this list accepts.").format(frappe.bold(escape_html(str(field))))
			)
		check_filter_value(field, value)
	return filters


def check_filter_value(field: str, value) -> None:
	"""A plain value, or an [operator, value] pair with a known operator; `in` and
	`not in` also take a list of plain values."""
	if is_plain_filter_value(value):
		return
	if isinstance(value, list | tuple) and len(value) == 2 and isinstance(value[0], str):
		operator, operand = value[0].lower(), value[1]
		if operator in LIST_FILTER_SET_OPERATORS and isinstance(operand, list | tuple):
			if all(is_plain_filter_value(v) for v in operand):
				return
		elif operator in LIST_FILTER_OPERATORS | LIST_FILTER_SET_OPERATORS and is_plain_filter_value(operand):
			return
	frappe.throw(
		_("The filter on {0} is not in a form this list accepts.").format(
			frappe.bold(escape_html(str(field)))
		)
	)


def is_plain_filter_value(value) -> bool:
	return value is None or isinstance(value, str | int | float | bool | date)


DEFAULT_PAGE_LENGTH = 24
MAX_PAGE_LENGTH = 120


def resolve_page_length(limit_page_length=None, default: int = DEFAULT_PAGE_LENGTH) -> int:
	"""How many rows a list endpoint returns for a client-supplied page size.

	`createListResource` sends `limit_page_length` and advances `start` by the
	same number, so an endpoint that ignores it hands back a page of a different
	size and the next page repeats rows. Bounded because these endpoints are
	open to guests and an unbounded page size is a cheap way to ask for a table.
	"""
	page_length = cint(limit_page_length) or default
	return min(max(page_length, 1), MAX_PAGE_LENGTH)


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_courses(
	filters: dict = None, start: int = 0, limit_page_length: int | str = None, order_by: str = None
) -> list:
	"""Returns the list of courses, most enrolled first unless `order_by` names another listed sort."""

	filters = check_list_filters(filters, COURSE_LIST_FILTERS)
	if order_by not in COURSE_LIST_ORDERS:
		order_by = "enrollments desc"
	# Every sort ties (no enrollments, no rating); without a tie-breaker the order,
	# and so what each page holds, changes between requests.
	order_by = f"{order_by}, name asc"

	self_scoped = is_self_scoped(filters)
	filters, or_filters, show_featured = update_course_filters(filters)
	restrict_to_published(filters, self_scoped)
	fields = get_course_fields()
	page_length = resolve_page_length(limit_page_length)
	start = cint(start)

	# Featured courses lead the list, and the query below excludes them, so the
	# two together are one sequence the caller pages through. Slicing has to
	# treat it that way: prepending them to a full page returned a page longer
	# than the one asked for, and since the caller advances `start` by the size
	# it asked for, the next page then repeated whatever the extras pushed past
	# the end.
	# Read only as far as the window: `len(featured)` below is the offset the rest
	# of the sequence starts at, and it is only needed when the window runs past
	# the featured rows, which is exactly when this read returned all of them.
	featured = (
		get_featured_courses(filters.copy(), or_filters, fields, start + page_length, order_by)
		if show_featured
		else []
	)
	courses = featured[start : start + page_length]
	remaining = page_length - len(courses)

	if remaining > 0:
		courses = courses + frappe.get_all(
			"LMS Course",
			filters=filters,
			fields=fields,
			or_filters=or_filters,
			order_by=order_by,
			start=max(start - len(featured), 0),
			page_length=remaining,
		)

	courses = get_enrollment_details(courses)
	courses = get_course_card_details(courses)
	return courses


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(int)
def get_course_count(filters: dict = None) -> int:
	"""How many courses the same filters `get_courses` takes actually match.

	The list footer cannot ask `frappe.client.get_count` for this: the tabs
	filter on `enrolled`, `created` and `live`, which are not fields, and the
	title search is an or_filter. Both only exist once `update_course_filters`
	has resolved them.
	"""
	filters = check_list_filters(filters, COURSE_LIST_FILTERS)

	self_scoped = is_self_scoped(filters)
	filters, or_filters, show_featured = update_course_filters(filters)
	restrict_to_published(filters, self_scoped)
	total = count_matching("LMS Course", filters, or_filters)
	if show_featured:
		# `update_course_filters` narrowed the query to featured=0 for the live
		# tab, so the featured rows it leads with are counted separately.
		total += count_matching("LMS Course", {**filters, "featured": 1}, or_filters)
	return total


def count_matching(doctype: str, filters: dict | list, or_filters: dict | list = None) -> int:
	"""Return row count for filters, including OR filters."""
	if not or_filters:
		return frappe.db.count(doctype, filters)
	return len(
		frappe.get_all(
			doctype,
			filters=filters,
			or_filters=or_filters,
			fields=["name"],
			limit_page_length=0,
		)
	)


def as_filter_conditions(filters: dict) -> list:
	"""The same filters as a list of conditions, which can hold two per field."""
	conditions = []
	for field, value in filters.items():
		if isinstance(value, list | tuple):
			conditions.append([field, value[0], value[1]])
		else:
			conditions.append([field, "=", value])
	return conditions


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_course_categories(filters: dict | None = None) -> list:
	"""The categories of the courses a list tab holds, from the filters `get_courses` takes.
	Without filters, every category used by published courses."""
	if filters is None:
		return get_published_categories("LMS Course")
	filters = _without_category(check_list_filters(filters, COURSE_LIST_FILTERS))
	self_scoped = is_self_scoped(filters)
	filters, or_filters, show_featured = update_course_filters(filters)
	if show_featured:
		filters.pop("featured", None)  # the live tab leads with its featured courses
	restrict_to_published(filters, self_scoped)
	return category_options(
		frappe.get_all(
			"LMS Course",
			filters={**filters, "category": ["is", "set"]},
			or_filters=or_filters,
			pluck="category",
			distinct=True,
			limit_page_length=0,
		)
	)


def _without_category(filters: dict) -> dict:
	"""A list's filters without the chosen category or the search, which the chips do not follow."""
	return {key: value for key, value in filters.items() if key not in ("category", "title")}


def category_options(categories: list[str]) -> list:
	"""Categories as chip options, sorted, after a clear option."""
	return [{"label": "", "value": None}] + [
		{"label": category, "value": category} for category in sorted(set(categories))
	]


# nosemgrep: security.guest-whitelisted-method - the batch list's own guest grant; guests are served only when guest access is on, and only category names of published batches.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_batch_categories(filters: dict | None = None) -> list:
	"""The categories of the batches a list tab holds, from the filters `get_batches` takes.
	Without filters, every category used by published batches."""
	if filters is None:
		return get_published_categories("LMS Batch")
	filters = _without_category(check_list_filters(filters, BATCH_LIST_FILTERS))
	self_scoped = is_self_scoped(filters)
	update_batch_filters(filters)
	restrict_to_published(filters, self_scoped)
	# Today's batches fall in a tab by the time of day, as the list settles them.
	conditions = exclude_batches_the_clock_decides(filters)
	if isinstance(conditions, dict):
		conditions = as_filter_conditions(conditions)
	return category_options(
		frappe.get_all(
			"LMS Batch",
			filters=[*conditions, ["category", "is", "set"]],
			pluck="category",
			distinct=True,
			limit_page_length=0,
		)
	)


def get_published_categories(doctype: str) -> list:
	"""Categories of published records, after a clear option. Bounded, so unpaged."""
	rows = frappe.get_all(
		doctype,
		filters={"published": 1, "category": ["is", "set"]},
		pluck="category",
		distinct=True,
		order_by="category asc",
		limit_page_length=0,
	)
	return [{"label": "", "value": None}] + [{"label": category, "value": category} for category in rows]


def get_course_card_details(courses: list) -> list:
	for course in courses:
		course.instructors = get_public_instructors("LMS Course", course.name)

		if course.paid_course and course.published == 1:
			course.amount, course.currency = get_price(
				"LMS Course", course.name, course.course_price, course.currency, course.enable_country_prices
			)
			course.price = fmt_money(course.amount, 0, course.currency)

	return courses


COURSE_SEARCH_FIELDS = ("title", "short_introduction", "tags")


def get_course_or_filters(filters: dict) -> list:
	"""Courses with a title, introduction or tag word that starts with the search.

	The description is HTML, so a substring search matched markup like `href`.
	"""
	term = get_search_term(filters.get("title"))
	return [
		[field, "like", pattern]
		for field in COURSE_SEARCH_FIELDS
		for pattern in (f"{term}%", f"% {term}%", f"%,{term}%")
	]


def get_search_term(value) -> str:
	"""The typed text from a plain value or a `["like", "%text%"]` filter."""
	if isinstance(value, list | tuple):
		value = value[1]
	return str(value).strip("%").strip()


def update_course_filters(filters: dict) -> tuple:
	or_filters = []
	show_featured = False

	if filters.get("title"):
		or_filters = get_course_or_filters(filters)
		del filters["title"]

	if filters.get("enrolled"):
		enrolled_courses = frappe.get_all("LMS Enrollment", {"member": frappe.session.user}, pluck="course")
		filters.update({"name": ["in", enrolled_courses]})
		del filters["enrolled"]

	if filters.get("created"):
		created_courses = frappe.get_all(
			"Course Instructor",
			{"instructor": frappe.session.user, "parenttype": "LMS Course"},
			pluck="parent",
		)
		filters.update({"name": ["in", created_courses]})
		del filters["created"]

	if filters.get("live"):
		filters.update({"featured": 0})
		show_featured = True
		del filters["live"]

	if filters.get("certification"):
		certified = frappe.get_all("LMS Course", {"enable_certification": 1}, pluck="name")
		if name := filters.get("name"):
			certified = [course for course in certified if course in name[1]]
		filters.update({"name": ["in", certified]})
		del filters["certification"]

	return filters, or_filters, show_featured


def get_enrollment_details(courses: list) -> list:
	for course in courses:
		filters = {
			"course": course.name,
			"member": frappe.session.user,
		}

		if frappe.db.exists("LMS Enrollment", filters):
			course.membership = frappe.db.get_value(
				"LMS Enrollment",
				filters,
				["name", "course", "current_lesson", "progress", "member"],
				as_dict=1,
			)

	return courses


def get_featured_courses(
	filters: dict, or_filters: list, fields: list, page_length: int, order_by: str = "enrollments desc"
) -> list:
	filters.update({"featured": 1})
	featured_courses = frappe.get_all(
		"LMS Course",
		filters=filters,
		fields=fields,
		or_filters=or_filters,
		order_by=order_by,
		page_length=page_length,
	)
	return featured_courses


def get_course_content_stats(course: str) -> dict:
	"""Counts a course's lessons and the quiz blocks across them. The lesson count is read live:
	the course's stored count waits for the hourly statistics job after a lesson is added."""
	quiz_count = 0
	lessons = 0

	for chapter in get_chapters(course):
		lesson_rows = frappe.get_all("Lesson Reference", {"parent": chapter.name}, ["lesson"])
		lessons += len(lesson_rows)
		for row in lesson_rows:
			content = frappe.db.get_value("Course Lesson", row.lesson, "content")
			for block in get_editorjs_blocks(content):
				if block.get("type") == "quiz":
					quiz_count += 1

	return {"quiz_count": quiz_count, "lessons": lessons}


def get_course_fields():
	return [
		"name",
		"title",
		"tags",
		"image",
		"video_link",
		"card_gradient",
		"icon",
		"short_introduction",
		"description",
		"published",
		"upcoming",
		"featured",
		"disable_self_learning",
		"published_on",
		"category",
		"status",
		"paid_course",
		"paid_certificate",
		"course_price",
		"currency",
		"enable_country_prices",
		"enable_certification",
		"evaluation",
		"lessons",
		"enrollments",
		"rating",
		# A course built with AI: its page shows a Plan tab, and its card what passing takes.
		"built_with_ai",
		"estimated_minutes",
		"require_passing_score",
		"passing_score",
	]


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(dict)
@answers_as_student("LMS Course")
def get_course_details(course: str, student_view: str | None = None):
	return build_course_details(course)


def build_course_details(course: str) -> dict:
	from lms.lms.permissions import can_author_course

	is_course_published = frappe.db.get_value("LMS Course", course, "published")
	membership = get_membership(course)
	if not is_course_published and not can_author_course(course) and not membership:
		return {}

	fields = get_course_fields()
	course_details = frappe.db.get_value(
		"LMS Course",
		course,
		fields,
		as_dict=1,
	)
	# A moderator can author any course, so the early return above is skipped even
	# for a course that no longer exists (e.g. just deleted). Bail before deref.
	if not course_details:
		return {}

	course_details.instructors = get_public_instructors("LMS Course", course_details.name)
	course_details.membership = membership
	course_details.rating_count = frappe.db.count("LMS Course Review", {"course": course})
	course_details.update(get_course_content_stats(course))
	# course_details.is_instructor = is_instructor(course_details.name)
	if course_details.paid_course or course_details.paid_certificate:
		amount, currency = get_price(
			"LMS Course",
			course_details.name,
			course_details.course_price,
			course_details.currency,
			course_details.enable_country_prices,
		)
		course_details.price = fmt_money(amount, 0, currency)

	if frappe.session.user == "Guest":
		course_details.is_instructor = False

	if course_details.membership and course_details.membership.current_lesson:
		# "Continue Learning" must not point at a locked lesson. get_lesson_gate keeps
		# the enrollment pointer when it is unlocked and substitutes the lesson the
		# student may actually open otherwise; it returns None when no gate applies.
		from lms.lms.permissions import get_lesson_gate

		_locked, resume = get_lesson_gate(course)
		course_details.current_lesson = get_lesson_index(resume or course_details.membership.current_lesson)

	return course_details


def get_categorized_courses(courses: list) -> dict:
	live, upcoming, new, enrolled, created, under_review = [], [], [], [], [], []

	for course in courses:
		if course.status == "Under Review":
			under_review.append(course)
		elif course.published and course.upcoming:
			upcoming.append(course)
		elif course.published:
			live.append(course)

		if course.published and not course.upcoming and course.published_on > add_months(getdate(), -3):
			new.append(course)

		if course.membership:
			enrolled.append(course)
		elif course.is_instructor:
			created.append(course)

		categories = [live, enrolled, created]
		for category in categories:
			category.sort(key=lambda x: cint(x.enrollments), reverse=True)

		live.sort(key=lambda x: x.featured, reverse=True)

	return {
		"live": live,
		"new": new,
		"upcoming": upcoming,
		"enrolled": enrolled,
		"created": created,
		"under_review": under_review,
	}


# No rate limit: learners load this on every lesson, and a per-IP limit would block teams behind one IP.
# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@guest_access_required(list)
@answers_as_student("LMS Course")
def get_course_outline(course: str, progress: bool = False, student_view: str | None = None) -> list:
	if not isinstance(course, str):
		frappe.throw(_("Course must be a string."))

	if not can_view_course(course):
		return []

	chapters = get_outline_chapter(course)
	if not chapters:
		return []

	# get_outline_chapter reads through frappe.qb, which consults no permission layer at
	# all — not the DocPerm rows, not the permlevel — and this endpoint answers guests.
	# can_author_course is the predicate the only reader's own save is refused on.
	if any(c.is_scorm_package and c.scorm_package for c in chapters) and not views_as_author(course):
		for chapter in chapters:
			chapter.scorm_package = None

	lesson_rows = get_outline_lessons([c.name for c in chapters])
	files_by_name = get_scorm_files(chapters)
	completed = get_completed_lessons(course, lesson_rows) if progress else set()

	from lms.lms.permissions import enforces_lesson_completion

	enforce = enforces_lesson_completion(course) if progress else False

	return build_outline(chapters, lesson_rows, files_by_name, completed, progress, enforce)


def can_view_course(course: str) -> bool:
	"""Whether the caller may read an individual course's structure.

	A published course is public. A draft is readable by a moderator, by its own
	instructors, and by a member already enrolled in it: unpublishing a course
	must not lock out the people who were already inside, which is the stance
	`resolve_lesson_access` takes for lessons.
	"""
	from lms.lms.permissions import can_author_course

	published = frappe.db.get_value("LMS Course", course, "published")
	if published is None:
		return False
	if published:
		return True
	if frappe.session.user == "Guest":
		return False
	return bool(can_author_course(course) or get_membership(course))


def get_outline_chapter(course: str) -> list:
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	CourseChapter = frappe.qb.DocType("Course Chapter")
	return (
		frappe.qb.from_(ChapterReference)
		.join(CourseChapter)
		.on(CourseChapter.name == ChapterReference.chapter)
		.select(
			ChapterReference.idx.as_("idx"),
			CourseChapter.name.as_("name"),
			CourseChapter.title.as_("title"),
			CourseChapter.is_scorm_package.as_("is_scorm_package"),
			CourseChapter.scorm_package.as_("scorm_package"),
		)
		.where(ChapterReference.parent == course)
		.orderby(ChapterReference.idx)
	).run(as_dict=True)


def get_outline_lessons(chapter_names: list) -> list:
	LessonReference = frappe.qb.DocType("Lesson Reference")
	CourseLesson = frappe.qb.DocType("Course Lesson")
	return (
		frappe.qb.from_(LessonReference)
		.join(CourseLesson)
		.on(CourseLesson.name == LessonReference.lesson)
		.select(
			LessonReference.parent.as_("chapter_name"),
			LessonReference.idx.as_("lesson_idx"),
			CourseLesson.name.as_("name"),
			CourseLesson.title.as_("title"),
			CourseLesson.include_in_preview.as_("include_in_preview"),
			CourseLesson.body.as_("body"),
			CourseLesson.content.as_("content"),
			CourseLesson.file_type.as_("file_type"),
			CourseLesson.course.as_("course"),
			CourseLesson.chapter.as_("chapter"),
		)
		.where(LessonReference.parent.isin(chapter_names))
		.orderby(LessonReference.idx)
	).run(as_dict=True)


def get_scorm_files(chapters: list) -> dict:
	file_names = [c.scorm_package for c in chapters if c.is_scorm_package and c.scorm_package]
	if not file_names:
		return {}
	files = frappe.get_all(
		"File",
		filters={"name": ("in", file_names)},
		fields=["name", "file_name", "file_size", "file_url"],
	)
	return {f.name: f for f in files}


def get_completed_lessons(course: str, lesson_rows: list) -> set:
	if frappe.session.user == "Guest" or not lesson_rows or hides_own_enrollment(course):
		return set()
	return set(
		frappe.get_all(
			"LMS Course Progress",
			filters={
				"course": course,
				"member": frappe.session.user,
				"status": "Complete",
				"lesson": ("in", [lr.name for lr in lesson_rows]),
			},
			pluck="lesson",
		)
	)


def compute_locked_lessons(ordered_lesson_names: list, completed: set) -> set:
	"""Lesson names a student may not open yet, given the course order and what they finished.

	A lesson is open when it is at or before the first incomplete lesson, or when the
	student already completed it (so enabling the setting mid-cohort never revokes
	access to work already done).

	Names are deduped on first occurrence: a lesson reachable from two chapters would
	otherwise be locked by its later occurrence and, since the return value is a set of
	names, lock its earlier one too — with lesson one locked, even the redirect target
	is locked and the course is a dead end.
	"""
	locked = set()
	seen = set()
	past_first_incomplete = False
	for name in ordered_lesson_names:
		if name in seen:
			continue
		seen.add(name)
		if name in completed:
			continue
		if past_first_incomplete:
			locked.add(name)
		else:
			past_first_incomplete = True
	return locked


def get_ordered_lesson_rows(course: str) -> list:
	"""Lesson identity rows for a course, in (chapter idx, lesson idx) order.

	Deliberately narrow. The lock rule needs nothing but names and order, so this must
	not reuse get_outline_lessons: that selects body and content, the two largest text
	columns, and every gated lesson view would then transfer the whole course.

	The joins mirror get_outline_chapter / get_outline_lessons exactly (both reference
	tables inner-joined to their target doctype) so this list and the one build_outline
	derives its locks from can never diverge over a dangling reference row.
	"""
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	CourseChapter = frappe.qb.DocType("Course Chapter")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	CourseLesson = frappe.qb.DocType("Course Lesson")
	return (
		frappe.qb.from_(ChapterReference)
		.join(CourseChapter)
		.on(CourseChapter.name == ChapterReference.chapter)
		.join(LessonReference)
		.on(LessonReference.parent == CourseChapter.name)
		.join(CourseLesson)
		.on(CourseLesson.name == LessonReference.lesson)
		.select(
			CourseLesson.name.as_("name"),
			ChapterReference.chapter.as_("chapter_name"),
			ChapterReference.idx.as_("chapter_idx"),
			LessonReference.idx.as_("lesson_idx"),
		)
		.where(ChapterReference.parent == course)
		.orderby(ChapterReference.idx)
		.orderby(LessonReference.idx)
	).run(as_dict=True)


def build_outline(
	chapters: list,
	lesson_rows: list,
	files_by_name: dict,
	completed: set,
	progress: bool,
	enforce_completion: bool = False,
) -> list:
	# The outline is the course sidebar: titles, order and icons. Lesson content
	# (video, quiz, question) belongs to get_lesson, which checks who may open it.
	chapter_idx_by_name = {c.name: c.idx for c in chapters}
	lessons_by_chapter = {}
	for lr in lesson_rows:
		lesson = frappe._dict(
			name=lr.name,
			title=lr.title,
			include_in_preview=lr.include_in_preview,
			icon=get_lesson_icon(lr.body, lr.content),
			file_type=lr.file_type,
			course=lr.course,
			chapter=lr.chapter,
			number=f"{chapter_idx_by_name[lr.chapter_name]}-{lr.lesson_idx}",
		)
		if progress:
			lesson.is_complete = lr.name in completed
		lessons_by_chapter.setdefault(lr.chapter_name, []).append(lesson)

	if progress and enforce_completion:
		ordered_names = [lesson.name for c in chapters for lesson in lessons_by_chapter.get(c.name, [])]
		locked = compute_locked_lessons(ordered_names, completed)
		for lessons in lessons_by_chapter.values():
			for lesson in lessons:
				lesson.locked = 1 if lesson.name in locked else 0

	outline = []
	for c in chapters:
		lessons = lessons_by_chapter.get(c.name, [])
		chapter = frappe._dict(
			name=c.name,
			title=c.title,
			is_scorm_package=c.is_scorm_package,
			scorm_package=c.scorm_package,
			idx=c.idx,
			lessons=lessons,
		)
		# The bare docname is what survives a deleted File row; the expansion is what
		# ChapterForm renders.
		if c.is_scorm_package and c.scorm_package and c.scorm_package in files_by_name:
			chapter.scorm_package = files_by_name[c.scorm_package]
		outline.append(chapter)
	return outline


def _gate_redirect(course: str) -> dict:
	"""The locked payload for a lesson number that resolves to nothing.

	Typing a lesson number that does not exist is the same URL tampering the gate is
	there to catch, so on a gated course it lands the student back on their current
	lesson rather than on the course page. Off a gated course the caller keeps the
	existing empty response.

	`not_found` travels with `locked` so the page can say which of the two happened:
	the lesson does not exist, and telling the student to finish the earlier lessons to
	unlock it would be a lie.
	"""
	from lms.lms.permissions import get_lesson_gate

	_locked, resume = get_lesson_gate(course)
	if not resume:
		return {}

	return {
		"locked": 1,
		"not_found": 1,
		"title": _("Lesson not found"),
		"course_title": frappe.db.get_value("LMS Course", course, "title"),
		"redirect_to": get_lesson_index(resume),
	}


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(dict)
@answers_as_student("LMS Course")
def get_lesson(course: str, chapter: int, lesson: int, student_view: str | None = None) -> dict:
	# Local import: permissions imports from utils at module load.
	from lms.lms.permissions import can_access_course

	# An unpublished course is authoring-only: its lesson and course titles stay with
	# its authors and learners, so the locked and no-preview answers below never run.
	if not can_access_course(course):
		return {}

	ChapterReference = frappe.qb.DocType("Chapter Reference")
	CourseChapter = frappe.qb.DocType("Course Chapter")

	chapter_row = (
		frappe.qb.from_(ChapterReference)
		.join(CourseChapter)
		.on(CourseChapter.name == ChapterReference.chapter)
		.select(ChapterReference.chapter.as_("name"), CourseChapter.title.as_("title"))
		.where(ChapterReference.parent == course)
		.where(ChapterReference.idx == chapter)
		.limit(1)
	).run(as_dict=1)
	if not chapter_row:
		return _gate_redirect(course)

	chapter_name = chapter_row[0].name
	chapter_title = chapter_row[0].title

	lesson_name = frappe.db.get_value("Lesson Reference", {"parent": chapter_name, "idx": lesson}, "lesson")
	if not lesson_name:
		return _gate_redirect(course)

	lesson_details = frappe.db.get_value(
		"Course Lesson",
		lesson_name,
		[
			"name",
			"title",
			"include_in_preview",
			"is_scorm_package",
			"body",
			"creation",
			"youtube",
			"quiz_id",
			"question",
			"file_type",
			"instructor_notes",
			"course",
			"content",
			"instructor_content",
		],
		as_dict=1,
	)

	if not lesson_details:
		return _gate_redirect(course)

	# Local import: permissions imports from utils at module load, so importing it
	# at the top of utils would create a cycle.
	from lms.lms.permissions import get_lesson_gate

	locked, resume = get_lesson_gate(course)
	if lesson_name in locked:
		return {
			"locked": 1,
			"title": lesson_details.title,
			"course_title": frappe.db.get_value("LMS Course", course, "title"),
			"redirect_to": get_lesson_index(resume) if resume else "1-1",
		}

	if lesson_details.is_scorm_package:
		return {
			"is_scorm_package": True,
			"chapter_name": chapter_name,
		}

	membership = get_membership(course)
	course_info = frappe.db.get_value(
		"LMS Course",
		course,
		["title", "paid_certificate", "disable_self_learning"],
		as_dict=1,
	)

	# Local import: permissions imports from utils at module load, so importing it
	# at the top of utils would create a cycle.
	from lms.lms.permissions import resolve_lesson_access

	# Resolve instructor status (governs instructor-only field visibility) and overall
	# access in one pass, so the instructor check isn't computed twice.
	is_instructor, can_access = resolve_lesson_access(lesson_name)
	if not can_access:
		return {
			"no_preview": 1,
			"title": lesson_details.title,
			"course_title": course_info.title,
			"disable_self_learning": course_info.disable_self_learning,
		}

	# instructor_content / instructor_notes are instructor-only (permissions.INSTRUCTOR_FIELDS).
	# Never leak them to students or preview guests, who also pass the gate above.
	if not is_instructor:
		lesson_details.instructor_content = None
		lesson_details.instructor_notes = None
		# A scenario's right answer and a role-play's rubric stay on the server.
		from lms.lms.ai.course_learning import learner_content

		lesson_details.content = learner_content(lesson_details.content)

	if frappe.session.user == "Guest":
		progress = 0
	else:
		progress = get_progress(course, lesson_details.name)

	neighbours = get_neighbour_lesson(course, chapter, lesson)

	lesson_details.chapter_title = chapter_title
	lesson_details.next = neighbours["next"]
	lesson_details.progress = progress
	lesson_details.prev = neighbours["prev"]
	lesson_details.membership = membership
	lesson_details.icon = get_lesson_icon(lesson_details.body, lesson_details.content)
	lesson_details.instructors = get_public_instructors("LMS Course", course)
	lesson_details.course_title = course_info.title
	lesson_details.paid_certificate = course_info.paid_certificate
	lesson_details.disable_self_learning = course_info.disable_self_learning
	lesson_details.videos = get_video_details(lesson_name, course)

	# Rewrite for EVERYONE, not just guests: native /private/files/ needs a Course
	# Lesson read role-perm that students/guests lack, so all private media is routed
	# through the access-gated serve_resource endpoint.
	lesson_details.content = rewrite_private_media(lesson_details.content)
	lesson_details.instructor_content = rewrite_private_media(lesson_details.instructor_content)

	return lesson_details


def get_video_details(lesson_name: str, course: str) -> list:
	if hides_own_enrollment(course):
		return []
	return frappe.get_all(
		"LMS Video Watch Duration",
		{"lesson": lesson_name, "member": frappe.session.user},
		["source", "watch_time"],
	)


def get_neighbour_lesson(course: str, chapter: int, lesson: int) -> dict:
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	LessonReference = frappe.qb.DocType("Lesson Reference")

	rows = (
		frappe.qb.from_(ChapterReference)
		.join(LessonReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.select(
			ChapterReference.idx.as_("chapter_idx"),
			LessonReference.idx.as_("lesson_idx"),
		)
		.where(ChapterReference.parent == course)
		.orderby(ChapterReference.idx)
		.orderby(LessonReference.idx)
	).run(as_dict=True)

	numbers = [f"{r.chapter_idx}.{r.lesson_idx}" for r in rows]
	current = f"{chapter}.{lesson}"
	try:
		index = numbers.index(current)
	except ValueError:
		return {"prev": None, "next": None}

	return {
		"prev": numbers[index - 1] if index > 0 else None,
		"next": numbers[index + 1] if index + 1 < len(numbers) else None,
	}


def can_view_batch(batch: str) -> bool:
	"""Who reads a batch: anyone once it is published, its students, and its staff."""
	from lms.lms.permissions import can_author_batch

	if frappe.db.get_value("LMS Batch", batch, "published"):
		return True
	if frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user}):
		return True
	return can_author_batch(batch)


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(dict)
@answers_as_student("LMS Batch")
def get_batch_details(batch: str, student_view: str | None = None):
	from lms.lms.permissions import (
		can_access_course,
		can_author_batch,
		can_instruct_batch,
		can_run_live_classes,
	)
	from lms.lms.student_view import batch_learners, hides_enrollment, is_viewing_as_student

	if not can_view_batch(batch):
		return {}

	# Anyone in the batch's People manages it; only editors change it.
	as_staff = not is_viewing_as_student("LMS Batch", batch)
	instructs = as_staff and can_instruct_batch(batch)
	can_manage = as_staff and can_author_batch(batch)
	is_student_enrolled = bool(
		frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user})
	) and not hides_enrollment("LMS Batch", batch)

	batch_details = frappe.db.get_value(
		"LMS Batch",
		batch,
		[
			"name",
			"title",
			"description",
			"batch_details",
			"batch_details_raw",
			"start_date",
			"end_date",
			"start_time",
			"end_time",
			"seat_count",
			"published",
			"amount",
			"currency",
			"enable_country_prices",
			"paid_batch",
			"evaluation_end_date",
			"allow_self_enrollment",
			"allow_late_enrollment",
			"last_enrollment_date",
			"certification",
			"evaluation",
			"timezone",
			"category",
			"zoom_account",
			"conferencing_provider",
			"google_meet_account",
			"video_link",
			"meta_image",
			"medium",
		],
		as_dict=True,
	)

	if not can_manage:
		# Only the staff who schedule classes need the conferencing accounts.
		batch_details.zoom_account = batch_details.google_meet_account = None
	batch_details.instructors = get_public_instructors("LMS Batch", batch)
	batch_details.can_manage = can_manage
	batch_details.can_change_instructors = instructs
	# The rule check_can_schedule_live_class applies.
	can_create_classes = frappe.has_permission("LMS Live Class", "create")
	batch_details.can_schedule_classes = as_staff and can_run_live_classes(batch) and can_create_classes
	batch_details.accept_enrollments = batch_details.start_date > getdate()

	if (
		not batch_details.accept_enrollments
		and batch_details.start_date == getdate()
		and get_time(batch_details.start_time) > get_time(nowtime())
	):
		batch_details.accept_enrollments = True
	set_late_enrollment(batch_details)

	batch_details.courses = frappe.get_all(
		"Batch Course", filters={"parent": batch}, fields=["course", "title", "evaluator"]
	)
	if not can_manage:
		batch_details.courses = [row for row in batch_details.courses if can_access_course(row.course)]
	for course in batch_details.courses:
		course.has_evaluator = bool(course.evaluator)
	hide_user_emails(batch_details.courses, "evaluator")
	batch_details.assessments = []
	if can_manage or is_student_enrolled:
		batch_details.assessments = frappe.get_all(
			"LMS Assessment", {"parent": batch}, ["assessment_name", "assessment_type"]
		)

	batch_details.is_student = is_student_enrolled
	batch_details.student_count = frappe.db.count("LMS Batch Enrollment", batch_learners(batch))

	if batch_details.paid_batch and (
		batch_details.start_date >= getdate() or batch_details.accept_enrollments
	):
		batch_details.amount, batch_details.currency = get_price(
			"LMS Batch",
			batch_details.name,
			batch_details.amount,
			batch_details.currency,
			batch_details.enable_country_prices,
		)
		batch_details.price = fmt_money(batch_details.amount, 0, batch_details.currency)

	if batch_details.seat_count:
		batch_details.seats_left = batch_details.seat_count - batch_details.student_count

	return batch_details


def set_late_enrollment(batch) -> None:
	"""A started batch with late enrolment still open takes learners, and says until when."""
	from lms.lms.doctype.lms_batch.lms_batch import get_enrollment_close_date, is_enrollment_open

	started = getdate(batch.start_date) < getdate() or bool(batch.start_time and has_started_today(batch))
	if not (started and batch.allow_late_enrollment and is_enrollment_open(batch)):
		return
	batch.accept_enrollments = True
	batch.enrollment_closes_on = get_enrollment_close_date(batch)


def categorize_batches(batches: list) -> dict:
	upcoming, archived, private, enrolled = [], [], [], []

	for batch in batches:
		if not batch.published:
			private.append(batch)
		elif getdate(batch.start_date) < getdate():
			archived.append(batch)
		elif getdate(batch.start_date) == getdate() and str(batch.start_time) < nowtime():
			archived.append(batch)
		else:
			upcoming.append(batch)

		if frappe.session.user != "Guest":
			if frappe.db.exists("LMS Batch Enrollment", {"member": frappe.session.user, "batch": batch.name}):
				enrolled.append(batch)

	categories = [archived, private, enrolled]
	for category in categories:
		category.sort(key=lambda x: x.start_date, reverse=True)

	upcoming.sort(key=lambda x: x.start_date)
	return {
		"upcoming": upcoming,
		"archived": archived,
		"private": private,
		"enrolled": enrolled,
	}


@request_cache
def get_country_code():
	ip = frappe.local.request_ip

	try:
		res = requests.get(
			f"http://ip-api.com/json/{ip}",
			timeout=3,
		)
		data = res.json()
		if data.get("status") != "fail":
			return frappe.db.get_value("Country", {"code": data.get("countryCode")}, "name")
	except Exception:
		pass
	return


def can_view_quiz_answers(show_answers, student_view: bool = False) -> bool:
	"""Whether the caller is entitled to a quiz's answer-key material.

	An explanation is written per option and authors normally write one only on
	the correct option, so shipping explanations with the question ships the
	answer. They go out to privileged users, and for a quiz that reveals answers
	as the learner goes: `Quiz.vue` renders the explanation out of this same payload
	right after `check_answer` and never refetches, so withholding them there
	would silently kill the feedback the setting exists for.
	"""
	if not student_view and PRIVILEGED_ROLES & set(frappe.get_roles()):
		return True

	return bool(show_answers)


@frappe.whitelist()
def get_quiz_with_questions(quiz: str, student_view: str | None = None) -> dict:
	"""Return the quiz doc plus every question's details in a single round trip.

	When scheduling blocks the quiz for a non-privileged user, question content
	is withheld so learners cannot inspect it before the window opens (or after
	it ends). Metadata including ``schedule_block_reason`` is still returned so
	the UI can show the availability message.
	"""
	from lms.lms.doctype.lms_question.lms_question import (
		QUESTION_EXPLANATION_FIELDS,
		QUESTION_OPTION_FIELDS,
	)
	from lms.lms.permissions import can_access_quiz
	from lms.lms.schedule_utils import enrich_schedule_payload
	from lms.lms.student_view import MODES

	if not isinstance(quiz, str):
		frappe.throw(_("Quiz must be a string."))

	if not can_access_quiz(quiz):
		frappe.logger("lms.security").warning(
			"Quiz access denied: user=%s quiz=%s", frappe.session.user, quiz
		)
		frappe.throw(_("You are not authorized to view this quiz."), frappe.PermissionError)

	quiz_doc = enrich_schedule_payload(frappe.get_doc("LMS Quiz", quiz).as_dict())
	reason = quiz_doc.get("schedule_block_reason")

	# Student view only drops the privileged-role bypasses, so it needs no author check.
	student_view = student_view in MODES
	privileged = not student_view and bool(PRIVILEGED_ROLES & set(frappe.get_roles()))
	withhold_questions = bool(reason) and not privileged

	# Kept when the questions are withheld: the attempt history needs it to show
	# instructor-graded scores as pending.
	quiz_doc["is_open_ended"] = any(
		row.get("type") == "Open Ended" for row in quiz_doc.get("questions") or []
	)

	questions_by_name = {}
	if withhold_questions:
		# Child rows only hold question names / marks; clearing them plus the
		# detail map keeps prompt/options out of the response entirely.
		quiz_doc["questions"] = []
	else:
		question_names = [
			row.get("question") for row in quiz_doc.get("questions") or [] if row.get("question")
		]
		if question_names:
			fields = [
				"name",
				"question",
				"type",
				"multiple",
				*QUESTION_OPTION_FIELDS,
			]
			if can_view_quiz_answers(quiz_doc.get("show_answers"), student_view):
				fields += QUESTION_EXPLANATION_FIELDS
			# nosemgrep: lms-unjustified-ignore-permissions - access gated by can_access_quiz above
			rows = frappe.get_all(
				"LMS Question",
				filters=[["name", "in", question_names]],
				fields=fields,
				ignore_permissions=True,
			)
			questions_by_name = {row["name"]: _rewrite_question_private_media(row) for row in rows}
			for child in quiz_doc.get("questions") or []:
				if child.get("question_detail"):
					child["question_detail"] = rewrite_private_media(
						child["question_detail"], QUESTION_PRIVATE_MEDIA_ENDPOINT
					)
		if not privileged:
			_keep_personal_questions(quiz_doc, questions_by_name)

	return {"quiz": quiz_doc, "questions_by_name": questions_by_name}


def _keep_personal_questions(quiz_doc: dict, questions_by_name: dict) -> None:
	"""An AI course's check shows each learner the questions picked for them; the browser's own
	shuffle and limit then keep exactly that set."""
	from lms.lms.ai.quiz_pick import personal_questions

	picked = personal_questions(quiz_doc, frappe.session.user)
	if picked is None:
		return
	# Each attempt gets a fresh pick, so the page asks again before a retake.
	quiz_doc["personal_pick"] = 1
	quiz_doc["questions"] = [row for row in quiz_doc["questions"] if row.get("question") in picked]
	for name in list(questions_by_name):
		if name not in picked:
			questions_by_name.pop(name)


def _rewrite_question_private_media(row: dict) -> dict:
	"""Route private images in a quiz question through serve_question_resource.

	Mirrors get_lesson's rewrite of lesson body media: the File rows stay private,
	and every reader hits the access-gated endpoint instead of /private/files/.
	"""
	from lms.lms.doctype.lms_question.lms_question import (
		QUESTION_EXPLANATION_FIELDS,
		QUESTION_OPTION_FIELDS,
	)

	for field in ("question", *QUESTION_OPTION_FIELDS, *QUESTION_EXPLANATION_FIELDS):
		if row.get(field):
			row[field] = rewrite_private_media(row[field], QUESTION_PRIVATE_MEDIA_ENDPOINT)
	return row


@frappe.whitelist()
def get_assignment(name: str) -> dict:
	"""Return an LMS Assignment with a server-computed schedule_block_reason.

	Mirrors ``frappe.client.get`` permission checks so callers cannot bypass
	DocPerm by hitting this whitelist directly.
	"""
	from lms.lms.permissions import can_grade_own_submission
	from lms.lms.schedule_utils import enrich_schedule_payload

	if not isinstance(name, str):
		frappe.throw(_("Assignment must be a string."))

	doc = frappe.get_doc("LMS Assignment", name)
	doc.check_permission("read")
	doc.apply_fieldlevel_read_permissions()
	details = enrich_schedule_payload(doc.as_dict())
	details["can_grade_own"] = can_grade_own_submission("LMS Assignment", name)
	return details


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
@answers_as_student("LMS Batch")
def get_batch_courses(batch: str, student_view: str | None = None) -> list:
	if not can_view_batch(batch):
		return []

	courses = []
	course_list = frappe.get_all("Batch Course", {"parent": batch}, ["name", "course"])

	for course in course_list:
		details = build_course_details(course.course)
		if details.get("name"):
			details.batch_course = course.name
			courses.append(details)

	return courses


@frappe.whitelist()
def get_assessments(batch: str) -> list:
	from lms.lms.permissions import can_author_batch

	member = frappe.session.user
	is_enrolled = frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member})
	is_admin = can_author_batch(batch, user=member)
	if not is_enrolled and not is_admin:
		frappe.throw(_("You are not authorized to view the assessments of this batch."))

	assessments = frappe.get_all(
		"LMS Assessment",
		{"parent": batch},
		["name", "assessment_type", "assessment_name"],
		order_by="idx",
	)

	for assessment in assessments:
		if assessment.assessment_type == "LMS Assignment":
			assessment = get_assignment_details(assessment, member)

		elif assessment.assessment_type == "LMS Quiz":
			assessment = get_quiz_details(assessment, member)

		elif assessment.assessment_type == "LMS Programming Exercise":
			assessment = get_exercise_details(assessment, member)

	return assessments


def get_assignment_details(assessment: dict, member: str) -> dict:
	assessment.title = frappe.db.get_value("LMS Assignment", assessment.assessment_name, "title")

	existing_submission = frappe.db.exists(
		{
			"doctype": "LMS Assignment Submission",
			"member": member,
			"assignment": assessment.assessment_name,
		}
	)
	assessment.completed = False
	if existing_submission:
		assessment.submission = frappe.db.get_value(
			"LMS Assignment Submission",
			existing_submission,
			["name", "status", "comments"],
			as_dict=True,
		)
		assessment.completed = True
		assessment.status = assessment.submission.status
	else:
		assessment.status = "Not Attempted"
		assessment.color = "red"

	assessment.edit_url = f"/assignments/edit/{assessment.assessment_name}"
	submission_name = existing_submission if existing_submission else "new"
	assessment.url = get_lms_route(f"assignment-submission/{assessment.assessment_name}/{submission_name}")

	return assessment


def get_quiz_details(assessment: dict, member: str) -> dict:
	assessment_details = frappe.db.get_value(
		"LMS Quiz", assessment.assessment_name, ["title", "passing_percentage"], as_dict=1
	)
	assessment.title = assessment_details.title

	existing_submission = frappe.get_all(
		"LMS Quiz Submission",
		{
			"member": member,
			"quiz": assessment.assessment_name,
		},
		["name", "score", "percentage"],
		order_by="percentage desc",
	)

	if len(existing_submission):
		assessment.submission = existing_submission[0]
		assessment.completed = True
		assessment.status = assessment.submission.percentage or assessment.submission.score
	else:
		assessment.status = "Not Attempted"
		assessment.color = "red"
		assessment.completed = False

	assessment.edit_url = f"/quizzes/edit/{assessment.assessment_name}"
	if len(existing_submission):
		assessment.url = f"/quiz-submission/{existing_submission[0].name}"
	else:
		assessment.url = f"/quiz/{assessment.assessment_name}"

	return assessment


def get_exercise_details(assessment: dict, member: str) -> dict:
	assessment.title = frappe.db.get_value("LMS Programming Exercise", assessment.assessment_name, "title")
	filters = {"member": member, "exercise": assessment.assessment_name}

	if frappe.db.exists("LMS Programming Exercise Submission", filters):
		assessment.submission = frappe.db.get_value(
			"LMS Programming Exercise Submission",
			filters,
			["name", "status"],
			as_dict=True,
		)
		assessment.completed = True
		assessment.status = assessment.submission.status
		assessment.edit_url = (
			f"/programming-exercise-submission/{assessment.assessment_name}/{assessment.submission.name}"
		)
	else:
		assessment.status = "Not Attempted"
		assessment.color = "red"
		assessment.completed = False
		assessment.edit_url = f"/programming-exercise-submission/{assessment.assessment_name}/new"

	return assessment


@frappe.whitelist()
def get_batch_student_progress(member: str, batch: str) -> dict:
	"""`member` is the student's enrollment in this batch, a username or a User name."""
	from lms.lms.permissions import can_author_batch

	# Staff of this batch only: a role alone says nothing about which batch.
	if not can_author_batch(batch):
		frappe.throw(_("You are not authorized to view the students of this batch."), frappe.PermissionError)
	if not isinstance(member, str):
		frappe.throw(_("Member must be a string."))

	member = frappe.db.get_value(
		"LMS Batch Enrollment", {"name": member, "batch": batch}, "member"
	) or resolve_user(member)
	if not member:
		frappe.throw(_("Student not found."), frappe.DoesNotExistError)
	# The batch's assessments may run elsewhere too; only this batch's students count.
	if not frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member}):
		frappe.throw(_("This student is not enrolled in this batch."), frappe.PermissionError)

	details = get_batch_student_details(member)
	calculate_student_progress(batch, details)
	return hide_user_emails([details], "name")[0]


def get_course_completion_stats(batch: str) -> list:
	"""Get completion counts per course in batch"""
	from lms.lms.student_view import learner_condition

	BatchCourse = frappe.qb.DocType("Batch Course")
	BatchEnrollment = frappe.qb.DocType("LMS Batch Enrollment")
	Enrollment = frappe.qb.DocType("LMS Enrollment")

	rows = (
		frappe.qb.from_(BatchCourse)
		.left_join(BatchEnrollment)
		.on((BatchEnrollment.batch == BatchCourse.parent) & learner_condition(BatchEnrollment))
		.left_join(Enrollment)
		.on((Enrollment.course == BatchCourse.course) & (Enrollment.member == BatchEnrollment.member))
		.where(BatchCourse.parent == batch)
		.groupby(BatchCourse.course, BatchCourse.title)
		.select(
			BatchCourse.title,
			fn.Count(Case().when(Enrollment.progress == 100, Enrollment.member)).distinct().as_("completed"),
		)
	).run(as_dict=True)

	return [{"task": row.title, "value": row.completed or 0} for row in rows]


def get_assignment_pass_stats(batch: str) -> list:
	"""Get pass counts per assignment in batch"""
	from lms.lms.student_view import learner_condition

	Assessment = frappe.qb.DocType("LMS Assessment")
	Assignment = frappe.qb.DocType("LMS Assignment")
	BatchEnrollment = frappe.qb.DocType("LMS Batch Enrollment")
	Submission = frappe.qb.DocType("LMS Assignment Submission")

	rows = (
		frappe.qb.from_(Assessment)
		.join(Assignment)
		.on(Assignment.name == Assessment.assessment_name)
		.left_join(BatchEnrollment)
		.on((BatchEnrollment.batch == Assessment.parent) & learner_condition(BatchEnrollment))
		.left_join(Submission)
		.on(
			(Submission.assignment == Assessment.assessment_name)
			& (Submission.member == BatchEnrollment.member)
		)
		.where((Assessment.parent == batch) & (Assessment.assessment_type == "LMS Assignment"))
		.groupby(Assessment.assessment_name, Assignment.title)
		.select(
			Assignment.title,
			fn.Count(Case().when(Submission.status == "Pass", Submission.member)).distinct().as_("passed"),
		)
	).run(as_dict=True)

	return [{"task": row.title, "value": row.passed or 0} for row in rows]


def get_quiz_pass_stats(batch: str) -> list:
	"""Get pass counts per quiz in batch"""
	from lms.lms.student_view import learner_condition

	Assessment = frappe.qb.DocType("LMS Assessment")
	Quiz = frappe.qb.DocType("LMS Quiz")
	BatchEnrollment = frappe.qb.DocType("LMS Batch Enrollment")
	Submission = frappe.qb.DocType("LMS Quiz Submission")

	rows = (
		frappe.qb.from_(Assessment)
		.join(Quiz)
		.on(Quiz.name == Assessment.assessment_name)
		.left_join(BatchEnrollment)
		.on((BatchEnrollment.batch == Assessment.parent) & learner_condition(BatchEnrollment))
		.left_join(Submission)
		.on((Submission.quiz == Assessment.assessment_name) & (Submission.member == BatchEnrollment.member))
		.where((Assessment.parent == batch) & (Assessment.assessment_type == "LMS Quiz"))
		.groupby(Assessment.assessment_name, Quiz.title)
		.select(
			Quiz.title,
			fn.Count(Case().when(Submission.percentage >= Submission.passing_percentage, Submission.member))
			.distinct()
			.as_("passed"),
		)
	).run(as_dict=True)

	return [{"task": row.title, "value": row.passed or 0} for row in rows]


@frappe.whitelist()
def get_batch_chart_data(batch: str) -> list:
	"""Get completion counts per course and assessment"""
	from lms.lms.permissions import can_author_batch

	if not can_author_batch(batch):
		frappe.throw(_("You are not authorized to view the chart data of this batch."))
	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("The specified batch does not exist."))

	return get_course_completion_stats(batch) + get_assignment_pass_stats(batch) + get_quiz_pass_stats(batch)


def get_batch_student_details(student: str) -> dict:
	details = frappe.db.get_value(
		"User",
		student,
		["full_name", "username", "last_active", "user_image", "name"],
		as_dict=True,
	)
	details.last_active = format_datetime(details.last_active, "dd MMM YY")
	return details


def calculate_student_progress(batch: str, details: dict):
	batch_courses = frappe.get_all("Batch Course", {"parent": batch}, ["course", "title"])
	assessments = frappe.get_all(
		"LMS Assessment",
		filters={"parent": batch},
		fields=["name", "assessment_type", "assessment_name"],
	)

	calculate_course_progress(batch_courses, details)
	calculate_assessment_progress(assessments, details)

	if len(batch_courses) + len(assessments):
		details.progress = flt(
			(
				(details.average_course_progress * len(batch_courses))
				+ (details.average_assessments_progress * len(assessments))
			)
			/ (len(batch_courses) + len(assessments)),
			2,
		)
	else:
		details.progress = 0


def calculate_course_progress(batch_courses: list, details: dict):
	course_progress = []
	details.courses = []
	for course in batch_courses:
		progress = (
			frappe.db.get_value(
				"LMS Enrollment", {"course": course.course, "member": details.name}, "progress"
			)
			or 0
		)
		details.courses.append({"course": course.course, "title": course.title, "progress": progress})
		course_progress.append(progress)

	details.average_course_progress = (
		flt(sum(course_progress) / len(batch_courses), 2) if len(batch_courses) else 0
	)


def calculate_assessment_progress(assessments: list, details: dict):
	assessments_completed = 0
	details.assessments = []

	for assessment in assessments:
		title = frappe.db.get_value(assessment.assessment_type, assessment.assessment_name, "title")
		assessment_info = has_submitted_assessment(
			assessment.assessment_name, assessment.assessment_type, details.name
		)
		assessment_info.title = title
		details.assessments.append(assessment_info)

		if assessment_info.result == "Pass":
			assessments_completed += 1

	details.average_assessments_progress = (
		flt((assessments_completed / len(assessments) * 100), 2) if len(assessments) else 0
	)


def has_submitted_assessment(assessment: str, assessment_type: str, member: str = None):
	if not member:
		member = frappe.session.user

	doctype, docfield, fields, not_attempted = get_assessment_meta(assessment_type)
	filters = {}
	filters[docfield] = assessment
	filters["member"] = member

	attempt = frappe.db.exists(doctype, filters)
	if attempt:
		return get_assessment_attempt_details(doctype, filters, fields, assessment_type, assessment)
	else:
		return frappe._dict(
			{
				"status": not_attempted,
				"result": "Failed",
			}
		)


def get_assessment_meta(assessment_type: str):
	if assessment_type == "LMS Assignment":
		doctype = "LMS Assignment Submission"
		docfield = "assignment"
		fields = ["status"]
		not_attempted = "Not Attempted"
	elif assessment_type == "LMS Quiz":
		doctype = "LMS Quiz Submission"
		docfield = "quiz"
		fields = ["percentage"]
		not_attempted = 0
	elif assessment_type == "LMS Programming Exercise":
		doctype = "LMS Programming Exercise Submission"
		docfield = "exercise"
		fields = ["status"]
		not_attempted = "Not Attempted"

	return doctype, docfield, fields, not_attempted


def get_assessment_attempt_details(
	doctype: str, filters: dict, fields: list, assessment_type: str, assessment: str
):
	fields.append("name")
	attempt_details = frappe.db.get_value(doctype, filters, fields, as_dict=1)
	if assessment_type == "LMS Quiz":
		result = "Failed"
		passing_percentage = frappe.db.get_value("LMS Quiz", assessment, "passing_percentage")
		if attempt_details.percentage >= passing_percentage:
			result = "Pass"
	else:
		result = attempt_details.status
	return frappe._dict(
		{
			"status": attempt_details.percentage if assessment_type == "LMS Quiz" else attempt_details.status,
			"result": result,
			"assessment": assessment,
			"type": assessment_type,
			"submission": attempt_details.name,
		}
	)


def can_access_topic(doctype: str, docname: str) -> bool:
	from lms.lms.permissions import can_author_course

	is_student = False
	if doctype == "Course Lesson":
		course = frappe.db.get_value("Course Lesson", docname, "course")
		is_student = frappe.db.exists("LMS Enrollment", {"course": course, "member": frappe.session.user})
		if not is_student and not can_author_course(course):
			return False
	elif doctype == "LMS Batch":
		from lms.lms.permissions import can_author_batch

		is_student = frappe.db.exists(
			"LMS Batch Enrollment", {"batch": docname, "member": frappe.session.user}
		)
		is_admin = can_author_batch(docname)
		if not is_student and not is_admin:
			return False
	else:
		# Only lessons and batches carry discussions.
		return False
	return True


@frappe.whitelist(methods=["POST"])
def get_discussion_topics(doctype: str, docname: str, single_thread: bool = False):
	frappe.has_permission("Discussion Topic", "read", throw=True)
	if not can_access_topic(doctype, docname):
		frappe.throw(_("You are not authorized to view the discussion topics for this item."))

	if single_thread:
		filters = {
			"reference_doctype": doctype,
			"reference_docname": docname,
		}
		topic = frappe.db.exists("Discussion Topic", filters)
		if topic:
			return frappe.db.get_value("Discussion Topic", topic, ["name"], as_dict=1)
		else:
			return create_discussion_topic(doctype, docname)
	topics = frappe.get_all(
		"Discussion Topic",
		{
			"reference_doctype": doctype,
			"reference_docname": docname,
		},
		["name", "title", "owner", "creation", "modified"],
		order_by="creation desc",
	)

	# Counted with the query builder rather than a SQL count in `fields`: newer
	# frappe versions refuse functions written as strings there, and the dict
	# form is not in v15.
	reply_counts = {}
	if topics:
		Reply = frappe.qb.DocType("Discussion Reply")
		rows = (
			frappe.qb.from_(Reply)
			.select(Reply.topic, fn.Count(Reply.name).as_("count"))
			.where(Reply.topic.isin([topic.name for topic in topics]))
			.groupby(Reply.topic)
			.run(as_dict=True)
		)
		reply_counts = {row.topic: row.count for row in rows}

	for topic in topics:
		topic.user = frappe.db.get_value("User", topic.owner, ["full_name", "user_image"], as_dict=True)
		# The topic's first reply is the question body itself, so the number of
		# answers is one less than the total reply count.
		topic.reply_count = max(reply_counts.get(topic.name, 0) - 1, 0)

	return hide_user_emails(topics, "owner")


def create_discussion_topic(doctype: str, docname: str) -> str:
	doc = frappe.new_doc("Discussion Topic")
	doc.update(
		{
			"title": docname,
			"reference_doctype": doctype,
			"reference_docname": docname,
		}
	)
	doc.flags.single_thread = True
	doc.insert()
	return doc


@frappe.whitelist()
def get_discussion_replies(topic: str):
	frappe.has_permission("Discussion Reply", "read", throw=True)
	topic_details = frappe.db.get_value(
		"Discussion Topic", topic, ["reference_doctype", "reference_docname"], as_dict=True
	)
	if not can_access_topic(topic_details.reference_doctype, topic_details.reference_docname):
		frappe.throw(_("You are not authorized to view the discussion replies for this topic."))

	replies = frappe.get_all(
		"Discussion Reply",
		{
			"topic": topic,
		},
		["name", "owner", "creation", "modified", "reply"],
		order_by="creation",
	)

	for reply in replies:
		reply.user = frappe.db.get_value("User", reply.owner, ["full_name", "user_image"], as_dict=True)
		reply.reply = rewrite_private_media_links(reply.reply, DISCUSSION_PRIVATE_MEDIA_ENDPOINT)

	return hide_user_emails(replies, "owner")


# Same ceiling as the lesson and quiz media endpoints: one hit per image, and a
# 429 shows only as a broken image.
@frappe.whitelist()
@rate_limit(limit=20000, seconds=60 * 60, user_based=True)
def serve_discussion_resource(file_url: str):
	"""Stream a private image from a discussion reply to anyone who can read the discussion.
	Only replies written by the uploader count, so pasting someone else's private file URL
	into a reply does not open it."""
	from lms.lms.doctype.course_lesson.course_lesson import _download_name, _serve_private_file

	frappe.has_permission("Discussion Reply", "read", throw=True)
	if not isinstance(file_url, str):
		frappe.throw(_("file_url must be a string"))

	file_url = unquote(file_url)
	if ".." in file_url or not file_url.startswith("/private/files/"):
		frappe.throw(_("Invalid file path"))

	uploads = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_private": 1},
		fields=["owner", "file_name", "file_url"],
		order_by="creation asc, name asc",
	)
	# The filter matches case-insensitively; the bytes on disk belong to one exact path.
	uploads = [row for row in uploads if row.file_url == file_url]
	if not uploads:
		deny_discussion_resource(file_url, "no matching private file")
		raise frappe.PermissionError

	# Frappe stores identical files once, so people who upload the same image share its URL.
	topics = get_topics_citing_upload(file_url, {upload.owner for upload in uploads})
	if not any(can_access_topic(topic.reference_doctype, topic.reference_docname) for topic in topics):
		deny_discussion_resource(file_url, "no readable discussion cites the file")
		raise frappe.PermissionError

	relative_path = file_url.removeprefix("/private")
	return _serve_private_file(relative_path, _download_name(uploads[0].file_name, relative_path))


def get_topics_citing_upload(file_url: str, uploaders: set[str]) -> list[dict]:
	Reply = frappe.qb.DocType("Discussion Reply")
	Topic = frappe.qb.DocType("Discussion Topic")
	# Replies are stored as HTML, where an & in the URL is &amp;.
	cited_url = escape(file_url, quote=False)
	replies = (
		frappe.qb.from_(Reply)
		.join(Topic)
		.on(Topic.name == Reply.topic)
		.select(Reply.reply, Topic.reference_doctype, Topic.reference_docname)
		.where(Reply.owner.isin(list(uploaders)) & (Locate(cited_url, Reply.reply) > 0))
		.run(as_dict=True)
	)
	# LOCATE ignores case on MariaDB, and Diagram.png and diagram.png are different files.
	return [reply for reply in replies if cited_url in reply.reply]


def deny_discussion_resource(file_url: str, reason: str):
	frappe.logger("lms.security").warning(
		"Discussion resource access denied: user=%s file_url=%s reason=%s",
		frappe.session.user,
		file_url,
		reason,
	)


@frappe.whitelist()
@rate_limit(limit=120, seconds=60 * 60, user_based=True)
def get_order_summary(doctype: str, docname: str, coupon: str | None = None, country: str | None = None):
	details = get_paid_course_details(docname) if doctype == "LMS Course" else get_paid_batch_details(docname)
	# Resolved once, so the currency and the GST cannot follow different countries.
	country = get_billing_country(country)

	regular_currency = details.currency
	details.amount, details.currency = get_price(
		doctype, docname, details.amount, details.currency, details.enable_country_prices, country
	)

	details.original_amount = details.amount
	details.original_amount_formatted = fmt_money(details.amount, 0, details.currency)

	adjust_amount_for_coupon(details, coupon, doctype, docname, regular_currency)
	get_gst_details(details, country)

	details.total_amount = details.amount
	details.total_amount_formatted = fmt_money(details.amount, 0, details.currency)

	return details


def can_view_billing_item(doctype: str, docname: str) -> bool:
	"""Whether the caller may know of the course or batch: hidden and missing read the same."""
	from lms.lms.permissions import can_access_course, can_author_batch

	if doctype == "LMS Course":
		return can_access_course(docname)
	return bool(frappe.db.get_value("LMS Batch", docname, "published")) or can_author_batch(docname)


def get_paid_course_details(docname: str) -> dict:
	details = frappe.db.get_value(
		"LMS Course",
		docname,
		[
			"title",
			"name",
			"paid_course",
			"paid_certificate",
			"course_price as amount",
			"currency",
			"enable_country_prices",
		],
		as_dict=True,
	)

	if not details or not can_view_billing_item("LMS Course", docname):
		frappe.throw(_("This course does not exist."), frappe.DoesNotExistError)

	if not details.paid_course and not details.paid_certificate:
		raise frappe.throw(_("This course is free."))

	return details


def get_paid_batch_details(docname: str) -> dict:
	details = frappe.db.get_value(
		"LMS Batch",
		docname,
		["title", "name", "paid_batch", "amount", "currency", "enable_country_prices"],
		as_dict=True,
	)

	if not details or not can_view_billing_item("LMS Batch", docname):
		frappe.throw(_("This batch does not exist."), frappe.DoesNotExistError)

	if not details.paid_batch:
		raise frappe.throw(_("To join this batch, please contact the Administrator."))

	return details


def adjust_amount_for_coupon(details: dict, coupon: str, doctype: str, docname: str, regular_currency: str):
	if not coupon:
		return
	discount_amount, subtotal, coupon_name = apply_coupon(
		doctype, docname, coupon, details.amount, details.currency, regular_currency
	)
	details.amount = subtotal
	details.discount_amount = discount_amount
	details.discount_amount_formatted = fmt_money(discount_amount, 0, details.currency)
	details.coupon = coupon_name


def get_gst_details(details: dict, country: str):
	if details.currency != "INR":
		return

	details.amount, details.gst_applied = apply_gst(details.amount, country)
	details.gst_amount_formatted = fmt_money(details.gst_applied, 0, details.currency)


def apply_coupon(
	doctype: str,
	docname: str,
	code: str,
	base_amount: float,
	currency: str,
	regular_currency: str,
):
	coupon = frappe.db.get_value(
		"LMS Coupon",
		{"code": code, "enabled": 1},
		[
			"expires_on",
			"usage_limit",
			"redemption_count",
			"discount_type",
			"percentage_discount",
			"fixed_amount_discount",
			"currency",
			"name",
		],
		as_dict=True,
	)
	# Every refusal reads the same, so the answer does not tell which codes exist.
	if not coupon or not is_coupon_usable(coupon, doctype, docname, currency, regular_currency):
		throw_coupon_not_valid()

	discount_amount = calculate_discount_amount(base_amount, coupon)
	subtotal = max(flt(base_amount) - flt(discount_amount), 0)

	return discount_amount, subtotal, coupon.name


def throw_coupon_not_valid():
	frappe.throw(_("This coupon code is not valid for this purchase."))


def is_coupon_usable(coupon: dict, doctype: str, docname: str, currency: str, regular_currency: str) -> bool:
	if coupon.expires_on and getdate(coupon.expires_on) < getdate():
		return False
	if coupon.usage_limit and cint(coupon.redemption_count) >= cint(coupon.usage_limit):
		return False
	# A fixed amount is in its own currency, or the regular price's, so it cannot come off another one.
	if coupon.discount_type == "Fixed Amount" and (coupon.currency or regular_currency) != currency:
		return False
	item = {"parent": coupon.name, "reference_doctype": doctype, "reference_name": docname}
	return bool(frappe.db.exists("LMS Coupon Item", item))


def calculate_discount_amount(base_amount: float, coupon: dict) -> float:
	discount_amount = 0

	if coupon.discount_type == "Percentage":
		discount_amount = (base_amount * coupon.percentage_discount) / 100
	elif coupon.discount_type == "Fixed Amount":
		discount_amount = coupon.fixed_amount_discount

	return max(min(flt(discount_amount), flt(base_amount)), 0)


@frappe.whitelist()
def get_lesson_creation_details(course: str, chapter: int, lesson: int) -> dict:
	from lms.lms.permissions import can_author_course, resolve_lesson_course

	if not can_author_course(course):
		frappe.throw(_("You do not have permission to edit this course."), frappe.PermissionError)
	chapter_name = frappe.db.get_value("Chapter Reference", {"parent": course, "idx": chapter}, "chapter")
	lesson_name = frappe.db.get_value("Lesson Reference", {"parent": chapter_name, "idx": lesson}, "lesson")

	if lesson_name:
		# An outline row can name any lesson, so the lesson's own course decides.
		if not can_author_course(resolve_lesson_course(lesson_name)):
			frappe.throw(_("You do not have permission to edit this lesson."), frappe.PermissionError)
		lesson_details = frappe.db.get_value(
			"Course Lesson",
			lesson_name,
			[
				"name",
				"title",
				"include_in_preview",
				"body",
				"content",
				"instructor_notes",
				"instructor_content",
				"youtube",
				"quiz_id",
			],
			as_dict=1,
		)

	return {
		"course_title": frappe.db.get_value("LMS Course", course, "title"),
		"chapter": frappe.db.get_value("Course Chapter", chapter_name, ["title", "name"], as_dict=True),
		"lesson": lesson_details if lesson_name else None,
	}


@frappe.whitelist()
def get_roles(name: str) -> dict:
	frappe.only_for(["Moderator", "Batch Evaluator"])
	return {
		"moderator": has_moderator_role(name),
		"course_creator": has_course_instructor_role(name),
		"batch_evaluator": has_evaluator_role(name),
		"lms_student": has_student_role(name),
	}


def publish_notifications(doc: Document, method: str):
	frappe.publish_realtime("publish_lms_notifications", user=doc.for_user, after_commit=True)


def update_payment_record(doctype: str, docname: str):
	data = get_payment_callback_data(doctype, docname)

	if not data or not data.get("payment"):
		return

	serialize_callbacks_without_the_constraint()

	if payment_already_recorded(data):
		return

	try:
		if not is_payment_for_this_checkout(data, doctype, docname):
			return
	except RazorpayUnavailableError:
		queue_payment_recheck(data, doctype, docname, frappe.flags.payment_recheck or 0)
		return

	try:
		update_payment_details(data)
	except Exception as e:
		if not frappe.db.is_unique_key_violation(e):
			raise
		# Another callback for the same gateway payment reached this first and is
		# crediting a different LMS Payment row. LMS Payment.payment_id is unique
		# precisely so that only one of them can.
		return

	complete_enrollment(data.payment, doctype, docname)


def get_payment_callback_data(doctype: str, docname: str) -> dict | None:
	"""The payload of the callback being handled, which is the only thing that
	says which payment the money arrived for.

	Only some gateways publish it, so fall back to the document's latest request.
	That fallback picks the wrong payment when a learner has an unpaid checkout
	open, which is why payment_already_recorded double-checks the gateway's own
	payment id before anything is credited."""
	data = frappe.flags.data

	if data and data.get("payment"):
		return frappe._dict(data)

	request = get_integration_requests(doctype, docname)

	if not request:
		return None

	return frappe._dict(json.loads(request[0].data))


def serialize_callbacks_without_the_constraint():
	"""A site carrying duplicate payment ids cannot take the unique constraint on
	LMS Payment.payment_id, and without it two callbacks for one gateway payment
	can be credited to different rows, which never lock each other.

	Take one lock every callback contends for instead. The DocType row of the
	table missing its constraint is an arbitrary choice, but it always exists and
	nothing else writes it outside a migrate. Payment callbacks then queue
	site-wide, which is coarse (and is why it only happens while the constraint
	is missing), but it puts them back in line, so the second one sees the first
	payment recorded."""
	# Imported here: lms_payment imports get_lms_route from this module.
	from lms.lms.doctype.lms_payment.lms_payment import has_unique_payment_id

	if has_unique_payment_id():
		return

	frappe.db.get_value("DocType", "LMS Payment", "name", for_update=True)


def payment_already_recorded(data: dict) -> bool:
	"""A gateway retries a callback it never got an answer to. The money arrived
	once, so the enrollment and the coupon redemption stay as they are.

	for_update holds the payment row until this transaction ends, so two retries
	arriving together cannot both read it as unrecorded and both credit it."""
	if frappe.db.get_value("LMS Payment", data.payment, "payment_received", for_update=True):
		return True

	payment_id = data.get(get_payment_id(data))

	if not payment_id:
		return False

	# Imported here: lms_payment imports get_lms_route from this module.
	from lms.lms.doctype.lms_payment.lms_payment import has_unique_payment_id

	if has_unique_payment_id():
		# Only sees callbacks that have already committed. Two arriving together are
		# kept apart by the unique constraint on payment_id, which is what makes
		# update_payment_details fail for whichever one loses.
		return bool(frappe.db.exists("LMS Payment", {"payment_id": payment_id}))

	# Without the constraint the callbacks queue on one lock instead. A plain read
	# could answer from a snapshot taken before that lock, as the gateway's own
	# request log insert takes one, and miss the callback that just committed.
	return bool(frappe.db.get_value("LMS Payment", {"payment_id": payment_id}, "name", for_update=True))


def is_payment_for_this_checkout(data: dict, doctype: str, docname: str) -> bool:
	"""The callback payload is built from the Integration Request, which the
	browser can amend, so only the LMS Payment row and the gateway's own record
	are trusted here."""
	payment = frappe.db.get_value(
		"LMS Payment",
		data.payment,
		[
			"name",
			"member",
			"payment_for_document_type",
			"payment_for_document",
			"currency",
			"amount",
			"amount_with_gst",
		],
		as_dict=True,
	)

	if not payment or payment.payment_for_document_type != doctype or payment.payment_for_document != docname:
		return refuse_payment(data, "The LMS Payment does not belong to this document.")

	if not data.get("razorpay_payment_id") and data.get("payment_gateway") != "Razorpay":
		# No gateway lookup backs this callback, so only the payment's own member may
		# complete it, and only for a charge the gateway completed at its full price.
		if payment.member != frappe.session.user:
			return refuse_payment(data, "The LMS Payment does not belong to this user.")
		return verify_gateway_request(data, payment)

	# Razorpay confirms the money arrived for this payment's order, so the callback
	# completes it whoever's session carries it: the buyer may have been logged out
	# by then, or the callback may arrive as Guest. complete_enrollment credits
	# payment.member, never the session.
	return verify_razorpay_payment(data, payment)


# What a checkout asked its gateway to charge, and what for.
CHARGE_FIELDS = ("amount", "currency", "payment", "reference_doctype", "reference_docname")


def keep_requested_charge(doc: Document, method: str | None = None) -> None:
	"""Integration Request: a gateway adds its answers to a checkout's request. The charge itself
	stays as first written, since `verify_gateway_request` compares it with the price."""
	before = doc.get_doc_before_save()
	if not before or before.reference_doctype not in ("LMS Course", "LMS Batch"):
		return
	# Razorpay stores the amount again in paise to capture it, and answers for its own payments.
	if before.integration_request_service == "Razorpay":
		return
	requested, updated = parse_request(before.data), parse_request(doc.data)
	kept = {field: value for field, value in updated.items() if field not in CHARGE_FIELDS}
	kept.update({field: requested[field] for field in CHARGE_FIELDS if field in requested})
	if kept != updated:
		doc.data = frappe.as_json(kept)


def parse_request(data: str | None) -> dict:
	try:
		request = json.loads(data or "{}")
	except ValueError:
		return {}
	return request if isinstance(request, dict) else {}


def verify_gateway_request(data: dict, payment: dict) -> bool:
	"""The checkout page sends the amount it wants charged, and the gateway charges
	exactly what its Integration Request records. That request turns Completed only
	once the gateway confirms the charge, so it is what says how much arrived."""
	request = get_completed_request(payment)
	if not request:
		return refuse_payment(data, "No completed gateway request exists for this LMS Payment.")

	if (request.get("currency") or "").upper() != (payment.currency or "").upper():
		return refuse_payment(data, f"The gateway charged {request.get('currency')}, not {payment.currency}.")

	# Compared unrounded: the gateway truncates to cents, so an amount that rounds
	# to the price can still be charged a cent short. The checkout URL carries the
	# total as the float's own text, so a genuine one differs only in float noise.
	expected = flt(get_payment_total(payment))
	if abs(flt(request.get("amount")) - expected) > 1e-6:
		return refuse_payment(data, f"The gateway charged {request.get('amount')}, not {expected}.")

	return True


def get_completed_request(payment: dict) -> dict | None:
	"""The newest Completed Integration Request the member raised for this payment."""
	rows = frappe.get_all(
		"Integration Request",
		filters={
			"reference_doctype": payment.payment_for_document_type,
			"reference_docname": payment.payment_for_document,
			"owner": payment.member,
			"status": "Completed",
		},
		pluck="data",
		order_by="creation desc",
		limit=20,
	)
	for raw in rows:
		request = parse_request(raw)
		# verify_razorpay_payment asks Razorpay about its own.
		if "razorpay_payment_id" not in request and request.get("payment") == payment.name:
			return request
	return None


def verify_razorpay_payment(data: dict, payment: dict) -> bool:
	payment_id = data.get("razorpay_payment_id")
	if not payment_id or not isinstance(payment_id, str):
		return refuse_payment(data, "The callback carries no Razorpay payment id.")

	try:
		client = get_razorpay_client()
		gateway_payment = frappe._dict(fetch_from_razorpay(client.payment.fetch, payment_id))
		order = None
		if gateway_payment.order_id:
			order = frappe._dict(fetch_from_razorpay(client.order.fetch, gateway_payment.order_id))
	except RazorpayUnavailableError:
		raise
	except Exception:
		return refuse_payment(data, f"Razorpay lookup failed:\n{frappe.get_traceback()}")

	mismatch = get_razorpay_mismatch(gateway_payment, order, payment)
	if mismatch:
		return refuse_payment(data, mismatch)

	data.order_id = order.id
	return True


RAZORPAY_LOOKUP_ATTEMPTS = 3
PAYMENT_RECHECKS = 3


class RazorpayUnavailableError(Exception):
	pass


def queue_payment_recheck(data: dict, doctype: str, docname: str, recheck: int = 0):
	"""The buyer has paid, so a lookup Razorpay could not answer is checked again
	from a background job rather than refused."""
	if recheck >= PAYMENT_RECHECKS:
		refuse_payment(data, "Razorpay could not be reached to verify it. Complete it by hand.")
		return
	frappe.enqueue(
		"lms.lms.utils.recheck_payment",
		queue="long",
		enqueue_after_commit=True,
		data=dict(data),
		doctype=doctype,
		docname=docname,
		recheck=recheck + 1,
	)


def recheck_payment(data: dict, doctype: str, docname: str, recheck: int):
	time.sleep(60 * recheck)
	frappe.flags.data = frappe._dict(data)
	frappe.flags.payment_recheck = recheck
	try:
		update_payment_record(doctype, docname)
	finally:
		frappe.flags.data = None
		frappe.flags.payment_recheck = None


def fetch_from_razorpay(fetch, record_id: str) -> dict:
	"""Retry the lookup while Razorpay is unreachable or failing on its side, so a
	paid checkout is not refused over a blip. An unknown id is refused at once."""
	from razorpay.errors import GatewayError, ServerError

	for attempt in range(RAZORPAY_LOOKUP_ATTEMPTS):
		try:
			return fetch(record_id)
		except (GatewayError, ServerError, requests.ConnectionError, requests.Timeout) as e:
			if attempt == RAZORPAY_LOOKUP_ATTEMPTS - 1:
				raise RazorpayUnavailableError(str(e)) from e
			time.sleep(attempt + 1)


def get_razorpay_client():
	from payments.utils import get_payment_gateway_controller

	controller = get_payment_gateway_controller("Razorpay")
	controller.init_client()
	return controller.client


def get_razorpay_mismatch(gateway_payment: dict, order: dict | None, payment: dict) -> str | None:
	if gateway_payment.status not in ("authorized", "captured"):
		return f"Razorpay payment status is {gateway_payment.status}."

	if not order or order.receipt != payment.name:
		return f"Razorpay order {gateway_payment.order_id} was not created for LMS Payment {payment.name}."

	if (gateway_payment.currency or "").upper() != (payment.currency or "").upper():
		return f"Razorpay payment currency {gateway_payment.currency} does not match {payment.currency}."

	expected = flt(get_payment_total(payment)) * 100
	if abs(cint(gateway_payment.amount) - expected) >= 1:
		return f"Razorpay payment amount {gateway_payment.amount} does not match {expected}."


def refuse_payment(data: dict, reason: str) -> bool:
	frappe.log_error(
		title="Payment callback refused",
		message=f"LMS Payment {data.get('payment')} for {frappe.session.user}: {reason}",
	)
	return False


def complete_enrollment(payment_name: str, doctype: str, docname: str):
	payment_doc = get_payment_doc(payment_name)

	if not payment_doc:
		frappe.log_error(
			title="Payment record missing while completing enrollment",
			message=f"LMS Payment {payment_name} was not found for {doctype} {docname}.",
			defer_insert=True,
		)
		frappe.throw(_("We could not find your payment record. Please contact the administrator."))

	# The payment's member, not the session: a callback can arrive as Guest or from
	# another session, and would otherwise enrol whoever carried it.
	member = payment_doc.member
	if payment_doc.payment_for_certificate:
		update_certificate_purchase(docname, payment_name, member)
	elif doctype == "LMS Course":
		enroll_in_course(docname, payment_name, member)
	else:
		enroll_paid_member_in_batch(docname, get_payment_details(payment_name), member)

	# Counted last: it locks the coupon row until the request commits, and
	# enrolling is the slower half of this transaction.
	update_coupon_redemption(payment_doc)


def get_integration_requests(doctype: str, docname: str):
	return frappe.get_all(
		"Integration Request",
		{
			"reference_doctype": doctype,
			"reference_docname": docname,
			"owner": frappe.session.user,
		},
		["data"],
		order_by="creation desc",
		limit=1,
	)


def get_payment_doc(payment_name: str) -> dict:
	return frappe.db.get_value(
		"LMS Payment",
		payment_name,
		[
			"name",
			"member",
			"coupon",
			"payment_for_document_type",
			"payment_for_document",
			"payment_for_certificate",
			"amount",
			"amount_with_gst",
		],
		as_dict=True,
	)


def update_payment_details(data: dict):
	payment_id = get_payment_id(data)

	frappe.db.set_value(
		"LMS Payment",
		data.payment,
		{
			"payment_received": 1,
			"payment_id": data.get(payment_id),
			"order_id": data.get("order_id"),
		},
	)
	telemetry.payment_received(data.payment)


def get_payment_id(data: dict) -> str:
	payment_gateway = data.get("payment_gateway")
	if payment_gateway == "Razorpay":
		payment_id = "razorpay_payment_id"
	elif "Stripe" in payment_gateway:
		payment_id = "stripe_token_id"
	else:
		payment_id = "order_id"
	return payment_id


def update_coupon_redemption(payment_doc: dict):
	"""Count one redemption against the coupon a completed payment used.

	Reached once per payment: payment_already_recorded turns a replayed callback
	away before it gets here."""
	if not payment_doc or not payment_doc.coupon:
		return

	if not get_payment_total(payment_doc):
		# No money was taken for a fully discounted order, so the limit can still refuse it.
		hold_coupon(payment_doc)

	# for_update locks the coupon row until this transaction ends, so the read
	# below and the write that follows cannot interleave with another redemption
	# and lose one of the two increments.
	coupon = frappe.db.get_value(
		"LMS Coupon",
		payment_doc.coupon,
		["usage_limit", "redemption_count"],
		as_dict=True,
		for_update=True,
	)

	if not coupon:
		return

	redemption_count = cint(coupon.redemption_count) + 1
	usage_limit = cint(coupon.usage_limit)

	if usage_limit and redemption_count > usage_limit:
		log_usage_limit_overshoot(payment_doc, redemption_count, usage_limit)

	frappe.db.set_value("LMS Coupon", payment_doc.coupon, "redemption_count", redemption_count)


# How long an unpaid order keeps its coupon from other orders.
COUPON_HOLD_SECONDS = 60 * 60


def hold_coupon(payment: dict):
	"""Refuse an order that would discount more purchases than the coupon's usage limit,
	counting the unpaid orders of the last hour. The buyer's unpaid orders for this same
	item are the ones this order replaces, so they do not count.

	Called after the order's own insert, which its gap lock could otherwise deadlock with.
	A callback locks a payment and then the coupon, so a payment it holds is not waited
	for: that order is being paid, and counts."""
	# Without a limit there is nothing to hold, and the buyers never wait for each other.
	if not cint(frappe.db.get_value("LMS Coupon", payment.coupon, "usage_limit")):
		return
	coupon = frappe.db.get_value(
		"LMS Coupon", payment.coupon, ["usage_limit", "redemption_count"], as_dict=True, for_update=True
	)
	left = cint(coupon.usage_limit) - cint(coupon.redemption_count)
	if left <= 0:
		throw_coupon_not_valid()

	item_fields = ("payment_for_document_type", "payment_for_document", "payment_for_certificate")
	filters = {"coupon": payment.coupon}
	orders = locked_get_all(
		"LMS Payment",
		filters,
		["name", "member", "creation", "payment_received", *item_fields],
		skip_locked=True,
	)
	being_paid = frappe.db.count(
		"LMS Payment",
		{**filters, "payment_received": 0, "name": ("not in", [order.name for order in orders])},
	)
	oldest = add_to_date(None, seconds=-COUPON_HOLD_SECONDS, as_datetime=True)
	unpaid = [order for order in orders if not order.payment_received and order.creation > oldest]
	others = [order for order in unpaid if order.member != payment.member]
	own = [
		order
		for order in unpaid
		if order.member == payment.member and any(order[field] != payment.get(field) for field in item_fields)
	]
	if being_paid + len(others) + len(own) < left:
		return
	if own:
		frappe.throw(
			_("You already used this coupon on another order. Pay for that order, or try again in an hour.")
		)
	frappe.throw(_("This coupon is being used in another purchase. Try again in an hour."))


def log_usage_limit_overshoot(payment_doc: dict, redemption_count: int, usage_limit: int):
	"""An order is held against the limit for an hour, so one paid later can pass it. The
	learner has already paid: record the redemption regardless and tell the operator."""
	# defer_insert keeps the Error Log write out of this transaction, so a
	# failure to log cannot roll back an enrollment the learner paid for.
	frappe.log_error(
		title="Coupon redeemed beyond its usage limit",
		message=f"Coupon {payment_doc.coupon} has {redemption_count} redemptions "
		f"against a usage limit of {usage_limit}.",
		defer_insert=True,
	)


def get_payment_total(payment_doc: dict) -> float:
	return flt(payment_doc.amount_with_gst) or flt(payment_doc.amount)


def enroll_in_course(course: str, payment_name: str, member: str):
	# A repeated payment callback is a no-op. The second of two concurrent callbacks
	# waits on the course lock and misses the first's row in its snapshot, so the
	# check below passes it; save_unless_enrolled then skips the duplicate.
	frappe.db.get_value("LMS Course", course, "name", for_update=True)

	if not frappe.db.exists("LMS Enrollment", {"member": member, "course": course}):
		enrollment = frappe.new_doc("LMS Enrollment")
		payment = frappe.db.get_value("LMS Payment", payment_name, ["name", "source"], as_dict=True)

		enrollment.update(
			{
				"member": member,
				"course": course,
				"payment": payment.name,
			}
		)
		# The member paid for this course, so it is theirs whoever's session the
		# callback arrived in.
		enrollment.flags.via_payment = True
		# nosemgrep: lms-unjustified-ignore-permissions - the gateway verified this member's payment for this course
		save_unless_enrolled(enrollment, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def enroll_in_batch(batch: str, payment_name: str = None):
	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("The specified batch does not exist."))

	payment_doc = get_payment_details(payment_name)
	create_enrollment(batch, payment_doc)


def get_payment_details(payment_name: str) -> dict:
	payment_doc = None
	if payment_name:
		payment_doc = frappe.db.get_value(
			"LMS Payment", payment_name, ["name", "source", "payment_received"], as_dict=True
		)
	return payment_doc


def create_enrollment(batch: str, payment_doc: dict = None):
	# Enrolling twice, as two concurrent clicks do, is a no-op.
	save_unless_enrolled(_new_batch_enrollment(batch, frappe.session.user, payment_doc))


def enroll_paid_member_in_batch(batch: str, payment_doc: dict, member: str):
	"""Enroll the member a verified payment is for, whoever's session the callback
	arrived in; see LMS Batch Enrollment's validate_owner."""
	enrollment = _new_batch_enrollment(batch, member, payment_doc)
	enrollment.flags.via_payment = True
	# nosemgrep: lms-unjustified-ignore-permissions - the gateway verified this member's payment for this batch
	save_unless_enrolled(enrollment, ignore_permissions=True)


def _new_batch_enrollment(batch: str, member: str, payment_doc: dict | None):
	enrollment = frappe.new_doc("LMS Batch Enrollment")
	enrollment.update({"member": member, "batch": batch})
	if payment_doc:
		enrollment.update({"payment": payment_doc.name, "source": payment_doc.source})
	return enrollment


def update_certificate_purchase(course: str, payment_name: str, member: str):
	# The purchase is recorded on the enrollment, so a learner who bought
	# certification without enrolling first would otherwise pay for nothing:
	# set_value with filters updates no rows and reports no error.
	enroll_in_course(course, payment_name, member)

	frappe.db.set_value(
		"LMS Enrollment",
		{"member": member, "course": course},
		{
			"purchased_certificate": 1,
			"payment": payment_name,
		},
	)


@frappe.whitelist()
def get_programs():
	if not guest_access_allowed():
		frappe.throw(_("Please login to view programs."))

	enrolled_programs = frappe.get_all(
		"LMS Program Member", {"member": frappe.session.user}, ["parent as name", "progress"]
	)
	for program in enrolled_programs:
		program.update(
			frappe.db.get_value(
				"LMS Program", program.name, ["name", "course_count", "member_count"], as_dict=True
			)
		)

	published_programs = frappe.get_all(
		"LMS Program",
		{
			"published": 1,
		},
		["name", "course_count", "member_count"],
	)

	programs_to_remove = []
	for program in published_programs:
		if program.name in [p.name for p in enrolled_programs]:
			programs_to_remove.append(program)
	published_programs = [program for program in published_programs if program not in programs_to_remove]

	return {
		"enrolled": enrolled_programs,
		"published": published_programs,
	}


@frappe.whitelist()
def get_program_details(program_name: str) -> dict:
	if not guest_access_allowed():
		frappe.throw(_("Please login to view program details."))

	is_published = frappe.db.get_value("LMS Program", program_name, "published")
	is_member = frappe.db.exists(
		"LMS Program Member", {"parent": program_name, "member": frappe.session.user}
	)
	if not is_published and not is_member:
		if not frappe.db.exists("LMS Program", program_name) or not frappe.has_permission(
			"LMS Program", "write", program_name
		):
			frappe.throw(_("You are not authorized to view the details of this program."))

	program = frappe.db.get_value(
		"LMS Program",
		program_name,
		[
			"name",
			"member_count",
			"course_count",
			"published",
			"enforce_course_order",
		],
		as_dict=1,
	)
	# The page asks here, not the generic API: a learner can't filter the member
	# rows by `member`, a field only the program's staff read.
	program.is_member = bool(is_member)
	program_courses = frappe.get_all(
		"LMS Program Course", {"parent": program_name}, ["course"], order_by="idx"
	)

	program.courses = []
	previous_progress = 0
	for i, course in enumerate(program_courses):
		details = get_course_details(course.course)
		if i == 0:
			details.eligible = True
		elif previous_progress == 100:
			details.eligible = True
		else:
			details.eligible = False

		previous_progress = details.membership.progress if details.membership else 0
		program.courses.append(details)
		if frappe.session.user != "Guest":
			program.progress = frappe.db.get_value(
				"LMS Program Member",
				{"parent": program_name, "member": frappe.session.user},
				"progress",
			)

	return program


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60, user_based=True)
def enroll_in_program(program: str):
	validate_program_enrollment(program)

	member = frappe.session.user
	# The program row lock makes a concurrent enrolment wait, then see this one's row.
	frappe.db.get_value("LMS Program", program, "name", for_update=True)
	members = {"parent": program, "parenttype": "LMS Program", "parentfield": "program_members"}
	if frappe.db.exists("LMS Program Member", {**members, "member": member}):
		return

	# Saving the program would rewrite every member row; insert the one row instead.
	member_count = frappe.db.count("LMS Program Member", members) + 1
	# nosemgrep: lms-unjustified-ignore-permissions - learners cannot write programs; the session user is enrolling only themselves in a published program
	frappe.get_doc(
		{"doctype": "LMS Program Member", **members, "member": member, "idx": member_count}
	).insert(ignore_permissions=True)
	frappe.db.set_value("LMS Program", program, "member_count", member_count)


def validate_program_enrollment(program: str):
	published = frappe.db.get_value("LMS Program", program, "published")
	if not published:
		frappe.throw(_("You cannot enroll in an unpublished program."))


# What a batch card shows. Every list that draws batch cards reads these.
BATCH_CARD_FIELDS = [
	"name",
	"title",
	"description",
	"seat_count",
	"paid_batch",
	"amount",
	"currency",
	"enable_country_prices",
	"start_date",
	"end_date",
	"start_time",
	"end_time",
	"timezone",
	"published",
	"category",
	"certification",
	"medium",
	"allow_late_enrollment",
	"last_enrollment_date",
]


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_batches(
	filters: dict = None,
	start: int = 0,
	order_by: str | None = "start_date",
	limit_page_length: int | str = None,
):
	filters = check_list_filters(filters, BATCH_LIST_FILTERS)
	# Batches sort by start date only; anything else falls back to the default.
	order_by = " ".join(order_by.lower().split()) if isinstance(order_by, str) else ""
	if order_by not in BATCH_LIST_ORDERS:
		order_by = "start_date"

	self_scoped = is_self_scoped(filters)
	update_batch_filters(filters)
	restrict_to_published(filters, self_scoped)
	# Batches share start dates; the name keeps the order, and so each page, stable.
	direction = "desc" if order_by.endswith("desc") else "asc"
	order_by = f"start_date {direction}, name {direction}"

	batches = frappe.get_all(
		"LMS Batch",
		filters=exclude_batches_the_clock_decides(filters),
		fields=BATCH_CARD_FIELDS,
		order_by=order_by,
		start=start,
		page_length=resolve_page_length(limit_page_length),
	)

	batches = get_batch_card_details(batches)
	return batches


def update_batch_filters(filters: dict) -> None:
	"""Turns the pseudo-filters the batch list offers into real ones, in place."""
	if filters.get("enrolled"):
		enrolled_batches = frappe.get_all(
			"LMS Batch Enrollment", {"member": frappe.session.user}, pluck="batch"
		)
		filters.update({"name": ["in", enrolled_batches]})
		del filters["enrolled"]

	if filters.get("created"):
		created_batches = frappe.get_all(
			"Course Instructor",
			{"instructor": frappe.session.user, "parenttype": "LMS Batch"},
			pluck="parent",
		)
		filters.update({"name": ["in", created_batches or [""]]})
		del filters["created"]


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(int)
def get_batch_count(filters: dict = None) -> int:
	"""How many batches the same filters `get_batches` takes actually match.

	The list footer cannot ask `frappe.client.get_count` for this: Active,
	Upcoming and Archived turn on the time of day, which `filters` cannot say.

	Counted as two COUNTs rather than by fetching the rows and repeating that
	pass over them: the endpoint is open to guests, so the work it does must not
	grow with the number of batches on the site.
	"""
	filters = check_list_filters(filters, BATCH_LIST_FILTERS)

	self_scoped = is_self_scoped(filters)
	update_batch_filters(filters)
	restrict_to_published(filters, self_scoped)
	total = count_matching("LMS Batch", filters)

	batch_type = get_batch_type(filters)
	if batch_type:
		total -= count_matching("LMS Batch", clock_decided_conditions(filters, batch_type))

	return total


def exclude_batches_the_clock_decides(filters: dict) -> dict | list:
	"""`filters` without the batches today's clock drops from the tab.

	Excluded in the query, not after it: dropping rows from a page the database
	already cut made the page short, which reads as the last page.
	"""
	batch_type = get_batch_type(filters)
	if not batch_type:
		return filters
	dropped = frappe.get_all("LMS Batch", clock_decided_conditions(filters, batch_type), pluck="name")
	if not dropped:
		return filters
	return [*as_filter_conditions(filters), ["name", "not in", dropped]]


def clock_decided_conditions(filters: dict, batch_type: str) -> list:
	"""The matching batches the time of day drops from a tab.

	Only today's are ever in question. Every other date the query has already
	settled. Upcoming drops the ones already under way; Archived, the ones still
	to come; Active, the ones that have already ended. Conditions are added rather
	than replacing the caller's date filter, so a tab asking for `start_date > today`
	still counts nothing today.
	"""
	if batch_type == "active":
		return as_filter_conditions(filters) + [
			["end_date", "=", getdate()],
			["end_time", "<", nowtime()],
		]

	started = "<" if batch_type == "upcoming" else ">="
	return as_filter_conditions(filters) + [
		["start_date", "=", getdate()],
		["start_time", started, nowtime()],
	]


def has_started_today(batch) -> bool:
	"""Whether a batch dated today has already begun.

	Compared as times rather than as strings. `start_time` comes back from the
	database as a timedelta, and `str()` renders a single-digit hour without a
	leading zero. That sorted "9:00:00" above "14:30:00", so a batch that began
	at nine that morning still counted as upcoming at half past two.
	"""
	if getdate(batch.start_date) != getdate():
		return False
	return to_timedelta(str(batch.start_time)) < to_timedelta(nowtime())


def get_batch_type(filters: dict) -> str:
	if ">" in _filter_operator(filters.get("end_date")):
		return "active"
	start_op = _filter_operator(filters.get("start_date"))
	if ">" in start_op:
		return "upcoming"
	if "<" in start_op:
		return "archived"
	return None


def _filter_operator(value) -> str:
	if isinstance(value, list | tuple) and value:
		return str(value[0])
	return ""


def get_batch_card_details(batches: list) -> list:
	from lms.lms.student_view import batch_learners

	enrolled = get_enrolled_batches([batch.name for batch in batches])
	for batch in batches:
		batch.instructors = get_public_instructors("LMS Batch", batch.name)
		batch.is_enrolled = batch.name in enrolled
		students_count = frappe.db.count("LMS Batch Enrollment", batch_learners(batch.name))

		if batch.seat_count:
			batch.seats_left = batch.seat_count - students_count

		set_late_enrollment(batch)
		if batch.paid_batch and (batch.start_date >= getdate() or batch.get("enrollment_closes_on")):
			batch.amount, batch.currency = get_price(
				"LMS Batch", batch.name, batch.amount, batch.currency, batch.enable_country_prices
			)
			batch.price = fmt_money(batch.amount, 0, batch.currency)

	return batches


def get_enrolled_batches(batches: list) -> set:
	"""Which of `batches` the current user is enrolled in."""
	if frappe.session.user == "Guest" or not batches:
		return set()
	return set(
		frappe.get_all(
			"LMS Batch Enrollment",
			{"member": frappe.session.user, "batch": ["in", batches]},
			pluck="batch",
		)
	)


def get_palette(full_name: str) -> list:
	"""
	Returns a color unique to each member for Avatar"""

	palette = [
		["--orange-avatar-bg", "--orange-avatar-color"],
		["--pink-avatar-bg", "--pink-avatar-color"],
		["--blue-avatar-bg", "--blue-avatar-color"],
		["--green-avatar-bg", "--green-avatar-color"],
		["--dark-green-avatar-bg", "--dark-green-avatar-color"],
		["--red-avatar-bg", "--red-avatar-color"],
		["--yellow-avatar-bg", "--yellow-avatar-color"],
		["--purple-avatar-bg", "--purple-avatar-color"],
		["--gray-avatar-bg", "--gray-avatar-color0"],
	]

	encoded_name = str(full_name).encode("utf-8")
	# Not a security hash — it only spreads names across the palette. Declaring that
	# keeps it working on FIPS-mode hosts, where a bare md5() raises.
	hash_name = hashlib.md5(encoded_name, usedforsecurity=False).hexdigest()
	idx = cint((int(hash_name[4:6], 16) + 1) / 5.33)
	return palette[idx % 8]


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
@rate_limit(limit=2000, seconds=60 * 60, user_based=True)
@guest_access_required(list)
def get_related_courses(course: str) -> list:
	related_course_details = []
	related_courses = frappe.get_all("Related Courses", {"parent": course}, order_by="idx", pluck="course")

	for related_course in related_courses:
		# get_course_details returns {} for courses the viewer can't see (e.g. a
		# related course that was unpublished after being tagged); skip those so
		# the frontend doesn't render a blank card.
		details = get_course_details(related_course)
		if details:
			related_course_details.append(details)
	return related_course_details


def persona_captured():
	frappe.db.set_single_value("LMS Settings", "persona_captured", 1)


@rate_limit(limit=20, seconds=60 * 60, user_based=True)
def count_discussion_topic():
	"""Refuse a user's 21st topic in an hour."""


@rate_limit(limit=120, seconds=60 * 60, user_based=True)
def count_discussion_reply():
	"""Refuse a user's 121st reply in an hour."""


@rate_limit(limit=20, seconds=60 * 60, user_based=True)
def count_discussion_question():
	"""As many as the topics they open."""


def limit_discussion_topics(doc: Document, method: str):
	# Opening a lesson starts its single thread; the learner posted nothing.
	if not doc.flags.single_thread:
		count_discussion_topic()


def limit_discussion_replies(doc: Document, method: str):
	# A question is its topic's first reply, sent after the topic is saved: refused as a reply,
	# it would leave the topic empty. A lesson's single thread, titled with the lesson's ID, asks none.
	topic = frappe.db.get_value(
		"Discussion Topic", doc.topic, ["owner", "title", "reference_docname"], as_dict=True
	)
	is_question = (
		topic
		and topic.owner == frappe.session.user
		and topic.title != topic.reference_docname
		and not frappe.db.exists("Discussion Reply", {"topic": doc.topic})
	)
	if is_question:
		count_discussion_question()
	else:
		count_discussion_reply()


def validate_discussion_reply(doc: Document, method: str):
	# Released frappe skips JSON-shaped HTML, and replies are mailed out as written.
	doc.reply = sanitize_rich_text(restore_private_media_links(doc.reply, DISCUSSION_PRIVATE_MEDIA_ENDPOINT))
	topic = frappe.db.get_value(
		"Discussion Topic", doc.topic, ["reference_doctype", "reference_docname"], as_dict=True
	)

	if topic.reference_doctype == "Course Lesson":
		validate_course_access(topic.reference_docname)

	elif topic.reference_doctype == "LMS Batch":
		validate_batch_access(topic.reference_docname)

	else:
		frappe.throw(_("Replies can only be posted under a lesson or a batch."), frappe.PermissionError)


def validate_discussion_topic(doc: Document, method: str):
	if doc.is_new():
		if not can_access_topic(doc.reference_doctype, doc.reference_docname):
			frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)
		return
	# Readers are chosen by the lesson or batch, so a move shows other people's replies to new ones.
	if doc.has_value_changed("reference_doctype") or doc.has_value_changed("reference_docname"):
		frappe.throw(_("A discussion cannot be moved to another lesson or batch."), frappe.PermissionError)


def validate_course_access(lesson: str):
	if not frappe.db.exists("Course Lesson", lesson):
		frappe.throw(_("The lesson does not exist."))

	if has_moderator_role():
		return

	if has_course_instructor_role():
		return

	course = frappe.db.get_value("Course Lesson", lesson, "course")
	enrollment_exists = frappe.db.exists("LMS Enrollment", {"member": frappe.session.user, "course": course})
	if not enrollment_exists:
		frappe.throw(_("You do not have access to this course."))


def validate_batch_access(batch: str):
	from lms.lms.permissions import can_author_batch

	if not frappe.db.exists("LMS Batch", batch):
		frappe.throw(_("The batch does not exist."))

	if can_author_batch(batch):
		return

	enrollment_exists = frappe.db.exists(
		"LMS Batch Enrollment", {"member": frappe.session.user, "batch": batch}
	)
	if not enrollment_exists:
		frappe.throw(_("You do not have access to this batch."))


def delete_discussions(reference_doctype: str, reference_docname: str):
	topics = frappe.get_all(
		"Discussion Topic",
		{"reference_doctype": reference_doctype, "reference_docname": reference_docname},
		pluck="name",
	)
	if topics:
		frappe.db.delete("Discussion Reply", {"topic": ("in", topics)})
		frappe.db.delete("Discussion Topic", {"name": ("in", topics)})


def views_as_author(course: str) -> bool:
	"""can_author_course, except where student view answers the course as a student."""
	from lms.lms.permissions import can_author_course
	from lms.lms.student_view import is_viewing_as_student

	return can_author_course(course) and not is_viewing_as_student("LMS Course", course)


def hides_own_enrollment(course: str, member: str | None = None) -> bool:
	"""A not-enrolled student view hides the caller's own enrollment and progress."""
	from lms.lms.student_view import hides_enrollment

	return (member or frappe.session.user) == frappe.session.user and hides_enrollment("LMS Course", course)


def has_lms_role():
	roles = frappe.get_roles()
	lms_roles = set(LMS_ROLES)
	user_roles = set(roles)
	return not lms_roles.isdisjoint(user_roles)


def recalculate_course_progress(course: str, member: str):
	# Locked before counting, so two completions for one enrollment recompute one after
	# the other and the second counts the first's lesson.
	membership = frappe.db.get_value(
		"LMS Enrollment",
		{
			"member": member,
			"course": course,
		},
		"name",
		for_update=True,
	)
	if not membership:
		# No enrollment to write, but the member's programs still need rolling up.
		update_program_progress(member)
		return

	progress = get_course_progress(course, member, for_update=True)

	# A raw set_value here fired no doc events at all, so On Update webhooks and
	# DocType Event scripts never ran. update_enrollment() writes outside the version
	# guard but dispatches the save events; on_update rolls up program progress.
	update_enrollment(membership, {"progress": progress})


def get_field_meta(doctype, fieldnames):
	"""Returns field metadata for 'fieldnames' from 'doctype'"""
	meta = frappe.get_meta(doctype)
	fieldnames_meta = {}

	for fieldname in fieldnames:
		field = meta.get_field(fieldname)
		if field:
			fieldnames_meta[fieldname] = {
				"reqd": field.reqd,
				"default": field.default,
				"description": field.description,
			}

	return fieldnames_meta


def is_demo_course(course: str) -> bool:
	from lms.lms.telemetry import demo_course

	return bool(course) and course == demo_course()


def sanitize_editorjs(raw):
	"""Sanitise lesson content without treating the JSON envelope as HTML.

	`content` carries `ignore_xss_filter`, so frappe's field-level `sanitize_html`
	no longer runs over it: it read the whole JSON document as markup and left the
	field unparseable. `sanitize_json` is the gate instead, string by string.

	Text that is not EditorJS JSON, even after `load_editorjs` repairs it, is
	HTML-escaped rather than cleaned: escaping is reversible, so the author can
	still recover it by hand. Content that nests too deeply is treated the same.
	"""
	try:
		data, _repaired = load_editorjs(raw)
		return dump_editorjs(drop_unsafe_embeds(sanitize_json(data)))
	except (TypeError, ValueError, RecursionError):
		return escape_markup(raw)


def get_editorjs_blocks(content):
	"""Return the EditorJS block list for `content`, or [] if it isn't EditorJS JSON.

	The lesson content field can legitimately hold non-JSON (e.g. a lesson edited from
	the Desk form, whose raw textarea has no EditorJS editor). Every reader of lesson
	content must go through this so a stray URL/text can't 500 a save, the course
	outline, the assessment list, or progress tracking. Mirrors sanitize_editorjs:
	fail soft instead of raising.
	"""
	try:
		data = json.loads(content)
	except (TypeError, ValueError):
		return []
	if not isinstance(data, dict):
		return []
	blocks = data.get("blocks")
	if not isinstance(blocks, list):
		return []
	# Keep only blocks a reader can safely reach block["data"][...] on: the block must be a
	# dict, and `data` (if present) must be a dict. A present-but-non-dict data (null, str,
	# or a list like {"type": "quiz", "data": "x"}) is dropped; note a plain `.get("data", {})` guard
	# wouldn't save the null case. Hand-authored/partial content must not AttributeError a
	# save, the outline, or progress tracking.
	valid_blocks = []
	for block in blocks:
		if not isinstance(block, dict):
			continue
		if "data" in block and not isinstance(block["data"], dict):
			continue
		valid_blocks.append(block)
	return valid_blocks


def _latest_exercise_submissions(exercises: list, member: str) -> dict:
	"""The member's latest submission of each programming exercise, by exercise."""
	latest = {}
	for row in frappe.get_all(
		"LMS Programming Exercise Submission",
		filters={"exercise": ["in", [name for name in exercises if name] or [""]], "member": member},
		fields=["name", "status", "exercise", "exercise_title", "creation"],
		order_by="creation desc",
	):
		latest.setdefault(row.exercise, row)
	return latest


# EditorJS nests a handful of levels, and a nested list adds two per level.
# Anything deeper is not lesson content, and walking it could exhaust the stack.
MAX_EDITORJS_DEPTH = 32


def sanitize_json(node, depth=0):
	if depth > MAX_EDITORJS_DEPTH:
		raise ValueError("Lesson content nests too deeply")
	if isinstance(node, dict):
		# A key with markup is never an EditorJS key. It is dropped, not cleaned, since
		# a cleaned key could equal a real one and overwrite its value.
		return {k: sanitize_json(v, depth + 1) for k, v in node.items() if sanitize_json(k) == k}
	if isinstance(node, list):
		return [sanitize_json(v, depth + 1) for v in node]
	if isinstance(node, str) and ("<" in node or ">" in node):
		return sanitize_html(node, always_sanitize=True, disallowed_tags=FORM_CONTROL_TAGS)
	return node


# The embed tool writes `data.embed` into an iframe `src` as is.
SAFE_EMBED_URL = re.compile(r"https?://[^\s\\\x00-\x1f\x7f]+", re.IGNORECASE)
YOUTUBE_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]+")


def is_safe_embed(data):
	url = data.get("embed")
	if not isinstance(url, str):
		return False
	if data.get("service") == "youtube" and YOUTUBE_VIDEO_ID.fullmatch(url):
		return True
	if not SAFE_EMBED_URL.fullmatch(url):
		return False
	try:
		host = urlsplit(url).hostname
	except ValueError:
		return False
	return bool(host) and host not in {frappe.local.site, urlsplit(get_url()).hostname}


def drop_unsafe_embeds(data):
	"""Drop embed blocks whose iframe source is not an external http(s) URL."""
	if not isinstance(data, dict) or not isinstance(data.get("blocks"), list):
		return data
	data["blocks"] = [
		block
		for block in data["blocks"]
		if not (isinstance(block, dict) and block.get("type") == "embed")
		or (isinstance(block.get("data"), dict) and is_safe_embed(block["data"]))
	]
	return data


# Rows written before `content` carried `ignore_xss_filter` were mangled by nh3
# reading the JSON as markup. Same list as SANITISER_ARTEFACTS in
# frontend/src/utils/lessonForm.ts, which undoes them on read.
SANITISER_ARTEFACTS = (
	(re.compile(r'="\\&quot;(.*?)\\&quot;"'), r'=\\"\1\\"'),
	(re.compile(r' rel="noopener noreferrer"'), r' rel=\\"noopener noreferrer\\"'),
)


def load_editorjs(raw):
	"""Parse lesson content as `(data, repaired)`, undoing the old sanitiser's
	artefacts if they stop it parsing. Escaping the mangled text instead would
	leave the lesson unreadable, so a title-only save repairs it here."""
	try:
		return json.loads(raw), False
	except (TypeError, ValueError):
		repaired = undo_sanitiser_artefacts(raw)
		if repaired == raw:
			raise
		return json.loads(repaired), True


def dump_editorjs(data):
	return json.dumps(data, separators=(",", ":"))


def escape_markup(raw):
	"""Text without `<` or `>` is kept, so text escaped once is not escaped again."""
	if isinstance(raw, str) and ("<" in raw or ">" in raw):
		return escape_html(raw)
	return raw


def undo_sanitiser_artefacts(raw):
	if not isinstance(raw, str):
		return raw
	for pattern, replacement in SANITISER_ARTEFACTS:
		raw = pattern.sub(replacement, raw)
	return raw
