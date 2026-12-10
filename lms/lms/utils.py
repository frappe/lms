import functools
import hashlib
import json
import re
from datetime import date
from urllib.parse import quote

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils import (
	cint,
	escape_html,
	get_email_address,
)
from frappe.utils.caching import request_cache, site_cache

from lms.lms.payment_callbacks import recheck_payment  # noqa: F401 - rechecks queued before the move
from lms.lms.people import can_grade

RE_SLUG_NOTALLOWED = re.compile("[^a-z0-9]+")
# Roles that bypass per-record LMS authorization checks (course/batch staff + admins).
PRIVILEGED_ROLES = {"Moderator", "LMS Instructor", "LMS Evaluator", "System Manager"}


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
	"""Users created before Frappe v17 have their email as ID. Drop each of `fields`
	that names another user or their email, whatever the caller's roles; the caller
	keeps their own."""
	own = {frappe.session.user, get_email_address()}
	for row in rows:
		for field in fields:
			if row.get(field) not in own:
				row.pop(field, None)
	return rows


# email-ids: `owner` and `modified_by` may reach learners once no user ID is an email.
def without_user_ids(doc: dict) -> dict:
	"""`doc` without `owner`, `modified_by` and `authors`, in it and its child rows."""
	for field in ("owner", "modified_by", "authors"):
		doc.pop(field, None)
	for rows in doc.values():
		if isinstance(rows, list):
			for row in rows:
				if isinstance(row, dict):
					without_user_ids(row)
	return doc


def set_instructors_by_username(doc: Document) -> None:
	"""Replace `doc.instructors` with the users named in `doc.instructor_usernames`, a list
	the editors send, so staff name each other without holding user IDs, which are emails
	for users created before Frappe v17. Runs before validate, after Frappe has reset the
	instructors to what a user without their permlevel may not change."""
	usernames = doc.get("instructor_usernames")
	if usernames is None:
		return
	if not isinstance(usernames, list) or not all(isinstance(username, str) for username in usernames):
		frappe.throw(_("Instructors must be a list of usernames."))
	doc.set("instructors", [{"instructor": get_user_by_username(username)} for username in usernames])


def get_user_by_username(username: str) -> str:
	"""The ID of the enabled user with `username`; throws if there is none."""
	user = frappe.db.get_value("User", {"username": username, "enabled": 1}, "name")
	if not user:
		frappe.throw(_("No user has the username {0}.").format(frappe.bold(username)))
	return user


def get_evaluator_by_username(username: str | None) -> str | None:
	"""The evaluator with `username`, who has a schedule, or None for no username."""
	if not username:
		return None
	if not isinstance(username, str):
		frappe.throw(_("The evaluator must be a username."))
	evaluator = get_user_by_username(username)
	if not (frappe.db.exists("Evaluator Schedule", evaluator) and can_grade(evaluator)):
		frappe.throw(_("{0} is not an evaluator.").format(frappe.bold(username)))
	return evaluator


def get_public_user(user: str | None) -> dict | None:
	"""`user` as other people see them: username, full name and image, never the ID or email."""
	if not user:
		return None
	return frappe.db.get_value("User", user, ["username", "full_name", "user_image"], as_dict=True)


def get_average_rating(course: str):
	ratings = [review.rating for review in get_course_review_rows(course)]
	if not len(ratings):
		return None
	return sum(ratings) / len(ratings)


def guest_access_allowed(user: str | None = None) -> bool:
	"""False only for Guest on a site that turned guest access off."""
	if (user or frappe.session.user) != "Guest":
		return True
	return bool(frappe.get_cached_value("LMS Settings", None, "allow_guest_access"))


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


def get_course_review_rows(course: str) -> list:
	"""Every review row, ungated: the course rating hook averages courses whose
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


def is_instructor(course: str) -> bool:
	instructors = get_instructors("LMS Course", course)
	for instructor in instructors:
		if instructor.name == frappe.session.user:
			return True
	return False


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


LIST_FILTER_OPERATORS = frozenset({"=", "!=", "<", "<=", ">", ">=", "like", "not like", "is"})
LIST_FILTER_SET_OPERATORS = frozenset({"in", "not in"})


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


COURSE_SEARCH_FIELDS = ("title", "short_introduction", "tags")


def get_search_term(value) -> str:
	"""The typed text from a plain value or a `["like", "%text%"]` filter."""
	if isinstance(value, list | tuple):
		value = value[1]
	return str(value).strip("%").strip()


@request_cache
def get_country_code():
	ip = getattr(frappe.local, "request_ip", None)
	# Jobs, the console and tests have no visitor to locate.
	if not ip:
		return None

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


def is_quiz_staff(quiz: str, student_view: bool = False) -> bool:
	"""Whether the caller works on this quiz (author, its course's or batch's staff, Moderator)
	and is not viewing it as a student. Staff see every question and the answer key."""
	from lms.lms.access.assessment import can_administer_assessment

	return not student_view and can_administer_assessment("LMS Quiz", quiz)


def can_view_quiz_answers(quiz: str, show_answers=None, student_view: bool = False) -> bool:
	"""Whether the caller may receive explanations, the quiz's answer key: its staff, and
	learners of a quiz that shows answers, one checked question at a time (check_answer)."""
	return bool(show_answers) or is_quiz_staff(quiz, student_view)


def get_questions_by_name(names: list[str], *, explanations: bool = False) -> dict[str, dict]:
	"""What a quiz shows of these LMS Questions: prompt, type and options, never which
	option is correct. Explanations only when asked for. Private media goes through
	serve_question_resource. Callers check access to the quiz first."""
	from lms.lms.doctype.lms_question.lms_question import (
		QUESTION_EXPLANATION_FIELDS,
		QUESTION_OPTION_FIELDS,
	)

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
	from lms.lms.doctype.lms_question.lms_question import (
		QUESTION_EXPLANATION_FIELDS,
		QUESTION_OPTION_FIELDS,
	)

	for field in ("question", *QUESTION_OPTION_FIELDS, *QUESTION_EXPLANATION_FIELDS):
		if row.get(field):
			row[field] = rewrite_private_media(row[field], QUESTION_PRIVATE_MEDIA_ENDPOINT)
	return row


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


def persona_captured():
	frappe.db.set_single_value("LMS Settings", "persona_captured", 1)


def delete_discussions(reference_doctype: str, reference_docname: str):
	topics = frappe.get_all(
		"Discussion Topic",
		{"reference_doctype": reference_doctype, "reference_docname": reference_docname},
		pluck="name",
	)
	if topics:
		frappe.db.delete("Discussion Reply", {"topic": ("in", topics)})
		frappe.db.delete("Discussion Topic", {"name": ("in", topics)})


def can_read_course(course: str) -> bool:
	"""Whether the caller may read the course, as its DocPerms and permission hooks decide."""
	from lms.lms.learner_access import can_read

	return (
		isinstance(course, str)
		and bool(frappe.db.exists("LMS Course", course))
		and can_read("LMS Course", course)
	)


def views_as_author(course: str) -> bool:
	"""can_author_course, except where student view answers the course as a student."""
	from lms.lms.access.course import can_author_course
	from lms.lms.student_view import is_viewing_as_student

	return can_author_course(course) and not is_viewing_as_student("LMS Course", course)


def hides_own_enrollment(course: str, member: str | None = None) -> bool:
	"""A not-enrolled student view hides the caller's own enrollment and progress."""
	from lms.lms.student_view import hides_enrollment

	return (member or frappe.session.user) == frappe.session.user and hides_enrollment("LMS Course", course)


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


def require_existing(doctype: str, name: str) -> None:
	"""Refuse a name that is not a stored record; an empty or non-string name would match every row."""
	if not isinstance(name, str) or not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} does not exist.").format(_(doctype), name), frappe.DoesNotExistError)
