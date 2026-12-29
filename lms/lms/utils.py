import functools
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.caching import site_cache

from lms.lms.telemetry import demo_course

RE_SLUG_NOTALLOWED = re.compile("[^a-z0-9]+")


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


def refuse_shared_name(doc: Document, method: str, old: str, new: str, merge: bool = False) -> None:
	"""before_rename: a rename keeps the rule generate_slug starts a course or batch with."""
	other = SLUGS_SHARED_WITH[doc.doctype]
	# Frappe strips the name only after this.
	if frappe.db.exists(other, new.strip()):
		frappe.throw(
			_("The name {0} is taken by a {1}. Choose another one.").format(new, _(other)),
			frappe.DuplicateEntryError,
		)


def generate_slug(title: str, doctype: str, reserved: frozenset[str] = frozenset()) -> str:
	slugs = set(reserved)
	for source in (doctype, SLUGS_SHARED_WITH.get(doctype)):
		if source:
			slugs |= set(frappe.get_all(source, pluck="name"))
	return slugify(title, used_slugs=slugs)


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


def views_as_author(course: str, user: str | None = None) -> bool:
	"""can_edit_course, except where student view answers the course as a student."""
	from lms.lms.access.course import can_edit_course
	from lms.lms.student_view import is_viewing_as_student

	return can_edit_course(course, user=user) and not is_viewing_as_student("LMS Course", course, user)


def hides_own_enrollment(course: str, member: str | None = None) -> bool:
	"""A not-enrolled student view hides the viewer's own enrollment and progress."""
	from lms.lms.student_view import hides_enrollment

	return hides_enrollment("LMS Course", course, member)


def is_demo_course(course: str) -> bool:
	return bool(course) and course == demo_course()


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
