import functools
import hashlib
import re
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import frappe
import requests
from frappe import _
from frappe.utils import (
	cint,
	get_email_address,
)
from frappe.utils.caching import request_cache, site_cache

from lms.lms.access.request_memo import memoize_for_request
from lms.lms.payments.callbacks import recheck_payment  # noqa: F401 - rechecks queued before the move
from lms.lms.users.public import get_instructors

RE_SLUG_NOTALLOWED = re.compile("[^a-z0-9]+")
# Roles that bypass per-record LMS authorization checks (course/batch staff + admins).
PRIVILEGED_ROLES = {"Moderator", "LMS Instructor", "LMS Evaluator", "System Manager"}


def get_lms_path() -> str:
	path = frappe.conf.get("lms_path") or "lms"
	return path.strip("/")


def get_lms_route(path: str = "") -> str:
	base = f"/{get_lms_path()}"
	if not path:
		return base
	return f"{base}/{path.lstrip('/')}"


def extend_bootinfo(bootinfo: dict) -> None:
	warn_if_lms_path_differs_from_routes()
	bootinfo["lms_path"] = get_lms_path()


@site_cache
def warn_if_lms_path_differs_from_routes() -> None:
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


def slugify(title: str, used_slugs: list = None) -> str:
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


def generate_slug(title: str, doctype: str, reserved: frozenset[str] = frozenset()) -> str:
	slugs = set(reserved)
	for source in (doctype, SLUGS_SHARED_WITH.get(doctype)):
		if source:
			slugs |= set(frappe.get_all(source, pluck="name"))
	return slugify(title, used_slugs=slugs)


MEMBERSHIP_FIELDS = [
	"name",
	"current_lesson",
	"progress",
	"member",
	"course",
	"purchased_certificate",
	"certificate",
]


def get_membership(course: str, member: str = None) -> bool | frappe._dict[str, Any]:
	if not member:
		member = frappe.session.user
	if hides_own_enrollment(course, member):
		return False
	return get_enrollment(course, member)


@memoize_for_request
def get_enrollment(course: str, member: str) -> bool | frappe._dict[str, Any]:
	"""`member`'s LMS Enrollment in `course`, or False; get_membership also honours student view."""
	filters = {"member": member, "course": course}
	return frappe.db.get_value("LMS Enrollment", filters, MEMBERSHIP_FIELDS, as_dict=True) or False


def get_memberships(courses: list[str]) -> dict[str, frappe._dict[str, Any]]:
	"""The caller's get_membership of each of `courses` they are enrolled in, in one query."""
	if not courses:
		return {}
	rows = frappe.get_all(
		"LMS Enrollment",
		filters={"member": frappe.session.user, "course": ["in", courses]},
		fields=MEMBERSHIP_FIELDS,
		order_by="creation desc",
	)
	memberships: dict[str, frappe._dict[str, Any]] = {}
	for row in rows:
		if not hides_own_enrollment(row.course):
			memberships.setdefault(row.course, row)
	return memberships


def get_average_rating(course: str) -> float | None:
	ratings = [review.rating for review in get_course_review_rows(course)]
	if not len(ratings):
		return None
	return sum(ratings) / len(ratings)


def guest_access_allowed(user: str | None = None) -> bool:
	"""False only for Guest on a site that turned guest access off."""
	if (user or frappe.session.user) != "Guest":
		return True
	return bool(frappe.get_cached_value("LMS Settings", None, "allow_guest_access"))


def guest_access_required(empty: type) -> Callable:
	"""Serve guests only when the site allows guest access; otherwise return `empty()`, such as
	list or int, so the caller gets an empty result of the usual type."""

	def decorator(fn: Callable) -> Callable:
		@functools.wraps(fn)
		def wrapper(*args: dict[str, Any] | int | str, **kwargs: Any) -> Any:
			if not guest_access_allowed():
				return empty()
			return fn(*args, **kwargs)

		return wrapper

	return decorator


def answers_as_student(doctype: str) -> Callable:
	"""The endpoint's `student_view` ("enrolled" or "not-enrolled") answers an author of the
	record named by its first argument as a plain student would be."""

	def decorator(fn: Callable) -> Callable:
		first = fn.__code__.co_varnames[0]

		@functools.wraps(fn)
		def wrapper(*args: int | str, **kwargs: Any) -> Any:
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


@request_cache
def get_country_code() -> str | None:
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
		# A buyer whose country is unknown pays the regular price, so say why.
		frappe.log_error(title="Could not find the visitor's country", defer_insert=True)
	return None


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


def persona_captured() -> None:
	frappe.db.set_single_value("LMS Settings", "persona_captured", 1)


def delete_discussions(reference_doctype: str, reference_docname: str) -> None:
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
		and frappe.get_cached_value("LMS Course", course, "name") is not None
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


def get_field_meta(doctype: str, fieldnames: Iterable[str]) -> dict[str, dict]:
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


@contextmanager
def acting_as(user: str) -> Iterator[None]:
	"""Run a step as `user`, then put this request's own session back as it was: set_user
	also overwrites the sid and session data."""
	session = frappe.local.session
	saved = (session.user, session.sid, session.data, frappe.local.form_dict)
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser - the callers pass the system or the learner a record belongs to; put back in finally
	frappe.set_user(user)
	try:
		yield
	finally:
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser - restores the request's own user
		frappe.set_user(saved[0])
		session.sid, session.data, frappe.local.form_dict = saved[1:]


def require_existing(doctype: str, name: str) -> None:
	"""Refuse a name that is not a stored record; an empty or non-string name would match every row."""
	if not isinstance(name, str) or not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} does not exist.").format(_(doctype), name), frappe.DoesNotExistError)
