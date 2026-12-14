import re
from typing import Any

import frappe
from bs4 import BeautifulSoup
from frappe import _
from frappe.core.api.file import get_file_chunk_size, get_max_file_size
from frappe.translate import get_translation_version, get_user_lang
from frappe.utils import get_system_timezone
from frappe.utils.data import escape_html
from frappe.utils.telemetry import capture

from lms.job.doctype.job_opportunity.job_opportunity import can_see_job
from lms.lms.access.batch import can_author_batch
from lms.lms.access.course import can_access_course
from lms.lms.learner_access import can_read
from lms.lms.roles import Member
from lms.lms.utils import (
	get_lms_path,
	get_lms_route,
	guest_access_allowed,
	resolve_text_direction,
	warn_if_lms_path_differs_from_routes,
)

no_cache = 1


def get_context() -> frappe._dict:
	context = frappe._dict()
	context.boot = get_boot()

	app_path = frappe.form_dict.get("app_path")
	favicon = frappe.db.get_single_value("Website Settings", "favicon") or "/assets/lms/frontend/favicon.png"
	title = frappe.db.get_single_value("Website Settings", "app_name") or "Frappe Learning"

	context.meta = get_meta(app_path, title, favicon)
	context.title = title
	context.favicon = favicon

	capture("active_site", "lms")
	return context


def get_boot() -> frappe._dict:
	warn_if_lms_path_differs_from_routes()
	lang = get_user_lang()

	return frappe._dict(
		{
			"read_only_mode": frappe.flags.read_only,
			"csrf_token": frappe.sessions.get_csrf_token(),
			"max_file_size": get_max_file_size(),
			"file_chunk_size": get_file_chunk_size(),
			"site_name": frappe.local.site,
			"lms_path": get_lms_path(),
			"lang": lang,
			"text_direction": resolve_text_direction(lang),
			"translations_version": get_translation_version(),
			"date_format": frappe.get_system_settings("date_format"),
			"timezone": {"system": get_system_timezone()},
		}
	)


def get_meta(app_path: str, title: str, favicon: str | None) -> frappe._dict:
	meta = frappe._dict()
	if app_path and guest_access_allowed():
		meta = get_meta_from_document(app_path)

	# A page the caller may not see gets no route tags either.
	route_meta = frappe.get_all("Website Meta Tag", {"parent": app_path}, ["key", "value"]) if meta else []
	description = frappe.db.get_single_value("LMS Settings", "meta_description")
	image = frappe.db.get_single_value("LMS Settings", "meta_image")
	keywords = frappe.db.get_single_value("LMS Settings", "meta_keywords")

	if len(route_meta) > 0:
		for row in route_meta:
			if row.key == "title":
				meta["title"] = row.value
			elif row.key == "image":
				meta["image"] = row.value
			elif row.key == "description":
				meta["description"] = f"{meta.get('description', '')} {row.value}"
			elif row.key == "keywords":
				meta["keywords"] = f"{meta.get('keywords', '')} {row.value}"
			elif row.key == "link":
				meta["link"] = row.value

	if not meta.get("title"):
		meta["title"] = title

	if not meta.get("description"):
		meta["description"] = description

	if not meta.get("image"):
		meta["image"] = image or favicon

	meta["keywords"] = f"{meta.get('keywords')}, {keywords}"

	if not meta:
		meta = {
			"title": title,
			"image": favicon,
			"description": description,
		}

	return meta


def can_access_batch(batch: str) -> bool:
	"""Published, or the caller authors or is enrolled in it."""
	if frappe.db.get_value("LMS Batch", batch, "published"):
		return True
	if can_author_batch(batch):
		return True
	return bool(frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": frappe.session.user}))


def get_meta_from_document(app_path: str) -> dict[str, Any] | frappe._dict:
	if app_path == "courses":
		return {
			"title": _("Course List"),
			"keywords": "All Courses, Courses, Learn",
			"link": get_lms_route("courses"),
		}

	if re.match(r"^courses/.*$", app_path):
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
			"LMS Course",
			course_name,
			["title", "image", "description", "tags"],
			as_dict=True,
		)

		if not course:
			return frappe._dict()

		if course.description:
			soup = BeautifulSoup(course.description, "html.parser")
			course.description = escape_html(soup.get_text())

		return {
			"title": course.title,
			"image": course.image,
			"description": course.description,
			"keywords": course.tags,
			"link": get_lms_route(f"courses/{course_name}"),
		}

	if app_path == "batches":
		return {
			"title": _("Batches"),
			"keywords": "All Batches, Batches, Learn",
			"link": get_lms_route("batches"),
		}
	if re.match(r"^batches/details/.*$", app_path):
		batch_name = app_path.split("/")[2]
		if not can_access_batch(batch_name):
			return frappe._dict()
		batch = frappe.db.get_value(
			"LMS Batch",
			batch_name,
			["title", "meta_image", "batch_details", "category", "medium"],
			as_dict=True,
		)

		if not batch:
			return frappe._dict()

		if batch.batch_details:
			soup = BeautifulSoup(batch.batch_details, "html.parser")
			batch.batch_details = escape_html(soup.get_text())

		return {
			"title": batch.title,
			"image": batch.meta_image,
			"description": batch.batch_details,
			"keywords": f"{batch.category} {batch.medium}",
			"link": get_lms_route(f"batches/details/{batch_name}"),
		}

	if re.match(r"^batches/.*$", app_path):
		batch_name = app_path.split("/")[1]
		if "new/edit" in app_path:
			return {
				"title": _("New Batch"),
				"keywords": "New Batch, Create Batch",
				"link": get_lms_route("batches/new/edit"),
			}
		if not can_access_batch(batch_name):
			return frappe._dict()
		batch = frappe.db.get_value(
			"LMS Batch",
			batch_name,
			["title", "meta_image", "batch_details", "category", "medium"],
			as_dict=True,
		)

		if not batch:
			return frappe._dict()

		if batch.batch_details:
			soup = BeautifulSoup(batch.batch_details, "html.parser")
			batch.batch_details = escape_html(soup.get_text())

		return {
			"title": batch.title,
			"image": batch.meta_image,
			"description": batch.batch_details,
			"keywords": f"{batch.category} {batch.medium}",
			"link": get_lms_route(f"batches/{batch_name}"),
		}

	if app_path == "job-openings":
		return {
			"title": _("Job Openings"),
			"keywords": "Job Openings, Jobs, Vacancies",
			"link": get_lms_route("job-openings"),
		}

	if re.match(r"^job-openings/.*$", app_path):
		job_opening_name = app_path.split("/")[1]
		job_opening = frappe.db.get_value(
			"Job Opportunity",
			job_opening_name,
			["job_title", "company_logo", "description", "status", "owner"],
			as_dict=True,
		)

		if not job_opening or not can_see_job(job_opening.status, job_opening.owner):
			return frappe._dict()

		if job_opening.description:
			soup = BeautifulSoup(job_opening.description, "html.parser")
			job_opening.description = escape_html(soup.get_text())

		return {
			"title": job_opening.job_title,
			"image": job_opening.company_logo,
			"description": job_opening.description,
			"keywords": "Job Openings, Jobs, Vacancies",
			"link": get_lms_route(f"job-openings/{job_opening_name}"),
		}

	if app_path == "statistics":
		return {
			"title": _("Statistics"),
			"keywords": "Enrollment Count, Completion, Signups",
			"link": get_lms_route("statistics"),
		}

	if re.match(r"^user/.*$", app_path):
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

		if user.bio:
			soup = BeautifulSoup(user.bio, "html.parser")
			user.bio = escape_html(soup.get_text())

		return {
			"title": user.full_name,
			"image": user.user_image,
			"description": user.bio,
			"keywords": f"{user.full_name}, {user.bio}",
			"link": get_lms_route(f"user/{username}"),
		}

	if re.match(r"^badges/.*/.*$", app_path):
		badgeName = app_path.split("/")[1]
		email = app_path.split("/")[2]
		badge = frappe.db.get_value(
			"LMS Badge",
			badgeName,
			["title", "image", "description"],
			as_dict=True,
		)

		if not badge:
			return frappe._dict()
		return {
			"title": badge.title,
			"image": badge.image,
			"description": badge.description,
			"keywords": f"{badge.title}, {badge.description}",
			"link": get_lms_route(f"badges/{badgeName}/{email}"),
		}

	if app_path == "quizzes":
		return {
			"title": _("Quizzes"),
			"keywords": "Quizzes, interactive quizzes, online quizzes",
			"link": get_lms_route("quizzes"),
		}

	if re.match(r"^quizzes/[^/]+$", app_path):
		quiz_name = app_path.split("/")[1]
		if not frappe.db.exists("LMS Quiz", quiz_name) or not can_read("LMS Quiz", quiz_name):
			return frappe._dict()
		title = frappe.db.get_value("LMS Quiz", quiz_name, "title")
		return {
			"title": title,
			"keywords": title,
			"link": get_lms_route(f"quizzes/{quiz_name}"),
		}

	if app_path == "assignments":
		return {
			"title": _("Assignments"),
			"keywords": "Assignments, interactive assignments, online assignments",
			"link": get_lms_route("assignments"),
		}

	if re.match(r"^assignments/edit/[^/]+$", app_path):
		assignment_name = app_path.split("/")[2]
		if not frappe.db.exists("LMS Assignment", assignment_name) or not can_read(
			"LMS Assignment", assignment_name
		):
			return frappe._dict()
		title = frappe.db.get_value("LMS Assignment", assignment_name, "title")
		return {
			"title": title,
			"keywords": title,
			"link": get_lms_route(f"assignments/edit/{assignment_name}"),
		}

	if app_path == "programs":
		return {
			"title": _("Programs"),
			"keywords": "All Programs, Programs, Learn",
			"link": get_lms_route("programs"),
		}

	if app_path == "certified-participants":
		return {
			"title": _("Certified Participants"),
			"keywords": "All Certified Participants, Certified Participants, Learn, Certification",
			"link": get_lms_route("certified-participants"),
		}

	return {}
