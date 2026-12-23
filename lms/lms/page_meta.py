"""Meta tags of the app's pages, and the description and keywords authors set on a course or batch page."""

import re
from collections.abc import Callable
from typing import Any

import frappe
from bs4 import BeautifulSoup
from frappe import _
from frappe.utils.data import escape_html

from lms.job.doctype.job_opportunity.job_opportunity import can_see_job
from lms.lms.access.batch import can_edit_batch
from lms.lms.access.course import can_access_course, can_edit_course
from lms.lms.learner_access import can_read
from lms.lms.roles import STAFF_ROLES, Member
from lms.lms.utils import get_lms_route, guest_access_allowed


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_meta_info(type: str, route: str) -> list[dict]:
	"""The meta tags of a course or batch page, for those who may edit them."""
	if not isinstance(type, str) or not isinstance(route, str):
		frappe.throw(_("Meta type and route must be strings."))
	validate_meta_data_permissions(type, route)
	return frappe.get_all("Website Meta Tag", {"parent": f"{type}/{route}"}, ["name", "key", "value"])


@frappe.whitelist(methods=["POST"])
def update_meta_info(meta_type: str, route: str, meta_tags: list) -> None:
	"""Set a course or batch page's description and keywords, for its authors."""
	frappe.only_for(STAFF_ROLES)
	if not isinstance(meta_type, str) or not isinstance(route, str):
		frappe.throw(_("Meta type and route must be strings."))
	validate_meta_data_permissions(meta_type, route)
	validate_meta_tags(meta_tags)

	parent_name = f"{meta_type}/{route}"
	for tag in meta_tags:
		existing_tag = frappe.db.exists(
			"Website Meta Tag",
			{
				"parent": parent_name,
				"parenttype": "Website Route Meta",
				"parentfield": "meta_tags",
				"key": tag["key"],
			},
		)
		if existing_tag:
			if not tag.get("value"):
				frappe.db.delete("Website Meta Tag", existing_tag)
				continue
			frappe.db.set_value("Website Meta Tag", existing_tag, "value", tag["value"])
		elif tag.get("value"):
			tag_properties = {
				"parent": parent_name,
				"parenttype": "Website Route Meta",
				"parentfield": "meta_tags",
				"key": tag["key"],
				"value": tag["value"],
			}

			parent_exists = frappe.db.exists("Website Route Meta", parent_name)
			if not parent_exists:
				create_meta(parent_name, tag_properties)
			else:
				create_meta_tag(tag_properties)


def validate_meta_tags(meta_tags: list) -> None:
	if not isinstance(meta_tags, list):
		frappe.throw(_("Meta tags should be a list."))
	for tag in meta_tags:
		if tag.get("value"):
			tag["value"] = frappe.utils.strip_html_tags(str(tag["value"]))


def create_meta(parent_name: str, tag_properties: dict) -> None:
	route_meta = frappe.new_doc("Website Route Meta")
	route_meta.update(
		{
			"__newname": parent_name,
		}
	)
	route_meta.append("meta_tags", tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	route_meta.insert(ignore_permissions=True)


def create_meta_tag(tag_properties: dict) -> None:
	new_tag = frappe.new_doc("Website Meta Tag")
	new_tag.update(tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	new_tag.insert(ignore_permissions=True)


def validate_meta_data_permissions(meta_type: str, route: str) -> None:
	if meta_type == "courses":
		allowed = can_edit_course(route)
	elif meta_type == "batches":
		allowed = can_edit_batch(route)
	else:
		allowed = False

	if not allowed:
		frappe.throw(_("You do not have permission to access these meta tags."), frappe.PermissionError)


def get_meta(app_path: str, title: str, favicon: str | None) -> frappe._dict:
	meta = frappe._dict()
	if app_path and guest_access_allowed():
		meta = get_meta_from_document(app_path)

	# A page the caller may not see gets no route tags either.
	if meta:
		for row in frappe.get_all("Website Meta Tag", {"parent": app_path}, ["key", "value"]):
			apply_route_tag(meta, row)

	description, image, keywords = frappe.get_cached_value(
		"LMS Settings", None, ["meta_description", "meta_image", "meta_keywords"]
	)
	meta["title"] = meta.get("title") or title
	meta["description"] = meta.get("description") or description
	meta["image"] = meta.get("image") or image or favicon
	meta["keywords"] = f"{meta.get('keywords')}, {keywords}"
	return meta


def apply_route_tag(meta: dict, row: frappe._dict) -> None:
	"""A route's tag replaces the page's title, image and link, and adds to its description and keywords."""
	if row.key in ("title", "image", "link"):
		meta[row.key] = row.value
	elif row.key in ("description", "keywords"):
		meta[row.key] = f"{meta.get(row.key, '')} {row.value}"


def plain_text(html: str | None) -> str | None:
	"""The text of an HTML field, escaped for a meta tag."""
	return escape_html(BeautifulSoup(html, "html.parser").get_text()) if html else html


def list_page_meta(title: str, keywords: str, route: str) -> dict[str, Any]:
	return {"title": title, "keywords": keywords, "link": get_lms_route(route)}


def course_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	if "new/edit" in app_path:
		return {
			"title": _("New Course"),
			"image": frappe.db.get_single_value("Website Settings", "banner_image"),
			"keywords": "New Course, Create Course",
			"link": get_lms_route("courses/new/edit"),
		}
	course_name = app_path.split("/")[1]
	if not can_access_course(course_name):
		return frappe._dict()
	course = frappe.db.get_value(
		"LMS Course", course_name, ["title", "image", "description", "tags"], as_dict=True
	)
	if not course:
		return frappe._dict()
	return {
		"title": course.title,
		"image": course.image,
		"description": plain_text(course.description),
		"keywords": course.tags,
		"link": get_lms_route(f"courses/{course_name}"),
	}


def batch_meta(batch_name: str, route: str) -> dict[str, Any] | frappe._dict:
	if not frappe.db.exists("LMS Batch", batch_name) or not can_read("LMS Batch", batch_name):
		return frappe._dict()
	batch = frappe.db.get_value(
		"LMS Batch",
		batch_name,
		["title", "meta_image", "batch_details", "category", "medium"],
		as_dict=True,
	)
	if not batch:
		return frappe._dict()
	return {
		"title": batch.title,
		"image": batch.meta_image,
		"description": plain_text(batch.batch_details),
		"keywords": f"{batch.category} {batch.medium}",
		"link": get_lms_route(route),
	}


def batch_details_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	batch_name = app_path.split("/")[2]
	return batch_meta(batch_name, f"batches/details/{batch_name}")


def batch_page_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	if "new/edit" in app_path:
		return list_page_meta(_("New Batch"), "New Batch, Create Batch", "batches/new/edit")
	batch_name = app_path.split("/")[1]
	return batch_meta(batch_name, f"batches/{batch_name}")


def job_opening_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	job_opening_name = app_path.split("/")[1]
	job_opening = frappe.db.get_value(
		"Job Opportunity",
		job_opening_name,
		["job_title", "company_logo", "description", "status", "owner"],
		as_dict=True,
	)
	if not job_opening or not can_see_job(job_opening.status, job_opening.owner):
		return frappe._dict()
	return {
		"title": job_opening.job_title,
		"image": job_opening.company_logo,
		"description": plain_text(job_opening.description),
		"keywords": "Job Openings, Jobs, Vacancies",
		"link": get_lms_route(f"job-openings/{job_opening_name}"),
	}


def user_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	username = app_path.split("/")[1]
	user = frappe.db.get_value(
		"User",
		{"username": username, "enabled": 1},
		["name", "full_name", "user_image", "bio"],
		as_dict=True,
	)
	# get_profile_details' rule: your own profile, or anyone's with an LMS role.
	if not user or (user.name != frappe.session.user and not Member().has_lms_role):
		return frappe._dict()
	user.bio = plain_text(user.bio)
	return {
		"title": user.full_name,
		"image": user.user_image,
		"description": user.bio,
		"keywords": f"{user.full_name}, {user.bio}",
		"link": get_lms_route(f"user/{username}"),
	}


def badge_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	_page, badge_name, email = app_path.split("/")[:3]
	badge = frappe.db.get_value("LMS Badge", badge_name, ["title", "image", "description"], as_dict=True)
	if not badge:
		return frappe._dict()
	return {
		"title": badge.title,
		"image": badge.image,
		"description": badge.description,
		"keywords": f"{badge.title}, {badge.description}",
		"link": get_lms_route(f"badges/{badge_name}/{email}"),
	}


def assessment_meta(doctype: str, name: str, route: str) -> dict[str, Any] | frappe._dict:
	if not frappe.db.exists(doctype, name) or not can_read(doctype, name):
		return frappe._dict()
	title = frappe.db.get_value(doctype, name, "title")
	return {"title": title, "keywords": title, "link": get_lms_route(route)}


def quiz_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	quiz_name = app_path.split("/")[1]
	return assessment_meta("LMS Quiz", quiz_name, f"quizzes/{quiz_name}")


def assignment_meta(app_path: str) -> dict[str, Any] | frappe._dict:
	assignment_name = app_path.split("/")[2]
	return assessment_meta("LMS Assignment", assignment_name, f"assignments/edit/{assignment_name}")


def get_list_pages() -> dict[str, Callable[[], dict[str, Any]]]:
	"""Each list page's meta builder. A function, so titles are translated per request."""
	return {
		"courses": lambda: list_page_meta(_("Course List"), "All Courses, Courses, Learn", "courses"),
		"batches": lambda: list_page_meta(_("Batches"), "All Batches, Batches, Learn", "batches"),
		"job-openings": lambda: list_page_meta(
			_("Job Openings"), "Job Openings, Jobs, Vacancies", "job-openings"
		),
		"statistics": lambda: list_page_meta(
			_("Statistics"), "Enrollment Count, Completion, Signups", "statistics"
		),
		"quizzes": lambda: list_page_meta(
			_("Quizzes"), "Quizzes, interactive quizzes, online quizzes", "quizzes"
		),
		"assignments": lambda: list_page_meta(
			_("Assignments"), "Assignments, interactive assignments, online assignments", "assignments"
		),
		"programs": lambda: list_page_meta(_("Programs"), "All Programs, Programs, Learn", "programs"),
		"certified-participants": lambda: list_page_meta(
			_("Certified Participants"),
			"All Certified Participants, Certified Participants, Learn, Certification",
			"certified-participants",
		),
	}


# In order: `batches/details/..` is tried before `batches/..`.
DOCUMENT_PAGES = (
	(r"^courses/.*$", course_meta),
	(r"^batches/details/.*$", batch_details_meta),
	(r"^batches/.*$", batch_page_meta),
	(r"^job-openings/.*$", job_opening_meta),
	(r"^user/.*$", user_meta),
	(r"^badges/.*/.*$", badge_meta),
	(r"^quizzes/[^/]+$", quiz_meta),
	(r"^assignments/edit/[^/]+$", assignment_meta),
)


def get_meta_from_document(app_path: str) -> dict[str, Any] | frappe._dict:
	"""The page's meta tags: none for a page the caller may not see, `{}` for a route with none."""
	list_pages = get_list_pages()
	if app_path in list_pages:
		return list_pages[app_path]()
	for pattern, build in DOCUMENT_PAGES:
		if re.match(pattern, app_path):
			return build(app_path)
	return {}
