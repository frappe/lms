"""API methods for the LMS."""

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

import frappe
from frappe import _
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.file.exceptions import MaxFileSizeReachedError
from frappe.email.email_body import get_message_id
from frappe.query_builder.functions import Cast_
from frappe.rate_limiter import rate_limit
from frappe.utils import (
	cint,
	flt,
	get_email_address,
	get_files_path,
	get_formatted_email,
	get_fullname,
	get_string_between,
)
from pypika import functions as fn

from lms.lms.access.assessment import ASSESSMENT_DOCTYPES, can_administer_assessment, can_author_assessment
from lms.lms.access.authored import stored_authors
from lms.lms.access.batch import can_instruct_batch
from lms.lms.access.course import can_author_course
from lms.lms.access.sharing import AssessmentAccess, get_access, set_access
from lms.lms.branding import get_file_info
from lms.lms.course_import_export import (
	export_course_zip,
	get_uploaded_zip_path,
	import_course_zip,
)
from lms.lms.roles import (
	LMS_ROLES,
	MODERATOR_ROLES,
	STAFF_ROLES,
	Member,
	Role,
)
from lms.lms.utils import (
	attach_file_to_doc,
	get_field_meta,
	has_message,
	prepare_inline_images,
	require_existing,
)


@frappe.whitelist(methods=["GET"])
def get_payment_field_meta() -> dict:
	"""Labels and options of the LMS Payment fields the Transactions page shows, for Moderators."""
	frappe.only_for(MODERATOR_ROLES)
	return get_field_meta(
		"LMS Payment",
		[
			"member",
			"billing_name",
			"source",
			"payment_for_document_type",
			"payment_for_document",
			"currency",
			"amount",
			"amount_with_gst",
			"original_amount",
			"discount_amount",
			"coupon",
			"coupon_code",
			"address",
			"gstin",
			"pan",
			"payment_id",
			"order_id",
			"member_consent",
		],
	)


@frappe.whitelist(methods=["GET", "POST"])
def search_currencies(
	doctype: str,
	txt: str,
	searchfield: str | None = None,
	start: int = 0,
	page_len: int = 10,
	filters: dict | str | None = None,
) -> list:
	"""search_link `query` for the pricing pickers: LMS roles cannot read Currency."""
	frappe.only_for(STAFF_ROLES)
	if not isinstance(txt, str):
		frappe.throw(_("Search text must be text."))

	return frappe.get_all(
		"Currency",
		filters={"enabled": 1, "name": ["like", f"%{txt}%"]},
		fields=["name"],
		order_by="name",
		limit_start=cint(start),
		limit_page_length=min(cint(page_len) or 10, 50),
		as_list=True,
	)


def check_app_permission():
	"""Check if the user has permission to access the app."""
	if frappe.session.user == "Administrator":
		return True

	return Member().has_lms_role


@frappe.whitelist(methods=["GET"])
def get_payment_gateway_details(payment_gateway: str) -> dict:
	"""A payment gateway's settings document and its fields, for Moderators."""
	frappe.only_for(MODERATOR_ROLES)
	gateway = frappe.get_doc("Payment Gateway", payment_gateway)

	if gateway.gateway_controller is None:
		try:
			data = frappe.get_doc(f"{payment_gateway} Settings").as_dict()
			meta = frappe.get_meta(f"{payment_gateway} Settings").fields
			doctype = f"{payment_gateway} Settings"
			docname = f"{payment_gateway} Settings"
		except Exception:
			frappe.throw(_("{0} Settings not found").format(payment_gateway))
	else:
		try:
			data = frappe.get_doc(gateway.gateway_settings, gateway.gateway_controller).as_dict()
			meta = frappe.get_meta(gateway.gateway_settings).fields
			doctype = gateway.gateway_settings
			docname = gateway.gateway_controller
		except Exception:
			frappe.throw(_("{0} Settings not found").format(payment_gateway))

	gateway_fields = get_transformed_fields(meta, data)

	return {
		"fields": gateway_fields,
		"data": data,
		"doctype": doctype,
		"docname": docname,
	}


def get_transformed_fields(meta: list, data: dict = None):
	transformed_fields = []
	for row in meta:
		if row.fieldtype not in ["Column Break", "Section Break"]:
			if row.fieldtype in ["Attach", "Attach Image"]:
				fieldtype = "Upload"
				if data and data.get(row.fieldname):
					data[row.fieldname] = get_file_info(data.get(row.fieldname))
			elif row.fieldtype == "Check":
				fieldtype = "checkbox"
			else:
				fieldtype = row.fieldtype

			field = {
				"label": row.label,
				"name": row.fieldname,
				"type": fieldtype,
			}

			if row.reqd:
				field["reqd"] = 1

			if row.options:
				field["options"] = row.options

			if row.default:
				field["default"] = row.default

			if row.description:
				field["description"] = row.description

			transformed_fields.append(field)

	return transformed_fields


@frappe.whitelist(methods=["GET"])
def get_new_gateway_fields(doctype: str) -> list[dict]:
	"""The fields of a `<Provider> Settings` doctype, for a Moderator adding that gateway."""
	frappe.only_for(MODERATOR_ROLES)
	if not doctype.endswith(" Settings"):
		frappe.throw(_("Only a payment provider's settings can be set up here."), frappe.PermissionError)
	try:
		meta = frappe.get_meta(doctype).fields
	except Exception:
		frappe.throw(_("{0} not found").format(doctype))

	transformed_fields = get_transformed_fields(meta)

	return transformed_fields


@frappe.whitelist(methods=["POST"])
def delete_course(course: str) -> None:
	"""Delete a course with its outline and learner records, for its authors."""
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this course."), frappe.PermissionError)
	require_existing("LMS Course", course)
	frappe.delete_doc("LMS Course", course)


@frappe.whitelist(methods=["POST"])
def delete_batch(batch: str) -> None:
	"""Delete a batch with its enrollments and classes, for its instructors."""
	if not can_instruct_batch(batch):
		frappe.throw(_("You do not have permission to delete this batch."), frappe.PermissionError)
	require_existing("LMS Batch", batch)
	# nosemgrep: lms-unjustified-ignore-permissions - can_instruct_batch is the gate; a tagged Course Creator holds no delete DocPerm
	frappe.delete_doc("LMS Batch", batch, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def send_contact_us_email(subject: str, content: str) -> str:
	"""Email the address configured in LMS Settings, images and all.

	The recipient is read here rather than taken from the request, which is what
	the browser's old call to frappe.core.doctype.communication.email.make did.
	"""
	if not isinstance(subject, str) or not isinstance(content, str):
		frappe.throw(_("Subject and message must both be text."))

	if not subject.strip():
		frappe.throw(_("Please add a subject."))

	if not has_message(content):
		frappe.throw(_("Please write a message."))

	recipient = frappe.db.get_single_value("LMS Settings", "contact_us_email")
	if not recipient:
		frappe.throw(_("This site has no contact address. Ask a moderator to set one in LMS Settings."))

	subject = subject.strip()
	message_id = get_string_between("<", get_message_id(), ">")
	# Every field that decides where this goes is set here, not accepted from the request.
	# nosemgrep: lms-unjustified-ignore-permissions - a student holds no create permission on Communication
	communication = frappe.get_doc(
		{
			"doctype": "Communication",
			"communication_type": "Communication",
			"communication_medium": "Email",
			"subject": subject,
			"content": content,
			"sender": get_email_address(),
			"sender_full_name": get_fullname(frappe.session.user),
			"recipients": recipient,
			"sent_or_received": "Sent",
			# Without it a reply cannot be threaded back to this record.
			"message_id": message_id,
		}
	).insert(ignore_permissions=True)

	# Built from the stored copy, which Communication sanitizes on save, rather
	# than from the request. The record keeps its `src` URLs, so it still
	# renders in Desk once the files below are attached to it; only the outgoing
	# message carries `embed`. Same split as Helpdesk's HD Ticket.
	body, inline_images = prepare_inline_images(communication.content)
	for image in inline_images:
		attach_file_to_doc(image["filename"], "Communication", communication.name)

	frappe.sendmail(
		recipients=[recipient],
		sender=get_formatted_email(frappe.session.user),
		subject=subject,
		content=body,
		inline_images=inline_images,
		communication=communication.name,
		message_id=message_id,
	)
	return communication.name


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


def validate_meta_tags(meta_tags: list):
	if not isinstance(meta_tags, list):
		frappe.throw(_("Meta tags should be a list."))
	for tag in meta_tags:
		if tag.get("value"):
			tag["value"] = frappe.utils.strip_html_tags(str(tag["value"]))


def create_meta(parent_name: str, tag_properties: dict):
	route_meta = frappe.new_doc("Website Route Meta")
	route_meta.update(
		{
			"__newname": parent_name,
		}
	)
	route_meta.append("meta_tags", tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	route_meta.insert(ignore_permissions=True)


def create_meta_tag(tag_properties: dict):
	new_tag = frappe.new_doc("Website Meta Tag")
	new_tag.update(tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	new_tag.insert(ignore_permissions=True)


def validate_meta_data_permissions(meta_type: str, route: str):
	if meta_type == "courses":
		allowed = can_author_course(route)
	elif meta_type == "batches":
		allowed = can_instruct_batch(route)
	else:
		allowed = False

	if not allowed:
		frappe.throw(_("You do not have permission to access these meta tags."), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def delete_programming_exercise(exercise: str) -> None:
	"""Delete an exercise and every submission to it, for those who may delete the exercise."""
	frappe.has_permission("LMS Programming Exercise", "delete", doc=exercise, throw=True)
	# The rows link to the exercise, so they go first. The exercise's authors may
	# clear every learner's row under it; the hook on each row agrees.
	submissions = frappe.get_all("LMS Programming Exercise Submission", {"exercise": exercise}, pluck="name")
	for submission in submissions:
		frappe.delete_doc("LMS Programming Exercise Submission", submission)
	frappe.delete_doc("LMS Programming Exercise", exercise)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_lesson_completion_stats(course: str) -> list[dict]:
	"""Per lesson, how many learners completed it and their average watch time, for the course's authors."""
	if not can_author_course(course):
		frappe.throw(
			_("You do not have permission to access lesson completion stats."), frappe.PermissionError
		)

	CourseProgress = frappe.qb.DocType("LMS Course Progress")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	Lesson = frappe.qb.DocType("Course Lesson")

	rows = (
		frappe.qb.from_(LessonReference)
		.join(ChapterReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.join(Lesson)
		.on(LessonReference.lesson == Lesson.name)
		.left_join(CourseProgress)
		.on(
			(CourseProgress.lesson == LessonReference.lesson)
			& (CourseProgress.course == course)
			& (CourseProgress.status == "Complete")
		)
		.select(
			LessonReference.idx,
			ChapterReference.idx.as_("chapter_idx"),
			CourseProgress.lesson,
			Lesson.title,
			Lesson.name.as_("lesson_name"),
			fn.Count(CourseProgress.name).as_("completion_count"),
		)
		.where(ChapterReference.parent == course)
		.groupby(LessonReference.lesson)
		.orderby(ChapterReference.idx, LessonReference.idx)
		.run(as_dict=True)
	)

	watch_seconds = _average_watch_seconds(course)
	for row in rows:
		row.watch_seconds = watch_seconds.get(row.lesson_name)
	return rows


def _average_watch_seconds(course: str) -> dict:
	"""Seconds of video a student who watched the lesson watched in it, on average.

	A lesson can hold several videos, so each student's time is summed first."""
	Watch = frappe.qb.DocType("LMS Video Watch Duration")
	per_member = (
		frappe.qb.from_(Watch)
		.select(
			Watch.lesson,
			fn.Sum(Cast_(Watch.watch_time, "DECIMAL(12,2)")).as_("seconds"),
		)
		.where(Watch.course == course)
		.groupby(Watch.lesson, Watch.member)
		.as_("per_member")
	)
	return {
		lesson: round(flt(seconds))
		for lesson, seconds in frappe.qb.from_(per_member)
		.select(per_member.lesson, fn.Avg(per_member.seconds))
		.groupby(per_member.lesson)
		.run()
	}


@frappe.whitelist(methods=["POST"])
def clear_demo_data() -> None:
	"""Remove the example course, batch and sample learners setup created. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	if not frappe.db.get_single_value("LMS Settings", "demo_data_present"):
		frappe.throw(_("This site has no demo data to clear."))
	from lms.demo.demo_data import clear_demo_data as clear

	clear()


@frappe.whitelist(methods=["GET", "POST"])
def search_users_by_role(
	txt: str = "",
	roles: str | list | None = None,
	page_length: int = 10,
	names: str | list | None = None,
) -> list[dict]:
	"""Users with `roles` in search_link format, each named by username, never by user ID
	or email: for users created before Frappe v17 the ID is the email. `txt` matches the full
	name or username; `names`, a list of usernames, skips the match and returns those users."""
	frappe.only_for(STAFF_ROLES)
	if not roles:
		return []

	if isinstance(roles, str):
		roles = json.loads(roles)

	if isinstance(names, str):
		names = json.loads(names)

	invalid_roles = set(roles) - set(LMS_ROLES)
	if invalid_roles:
		frappe.throw(_("Cannot search for roles: {0}").format(", ".join(invalid_roles)))

	users_with_roles = frappe.get_all(
		"Has Role",
		filters={"role": ["in", roles], "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)

	if not users_with_roles:
		return []

	filters = [
		["name", "in", users_with_roles],
		["name", "not in", ["Administrator", "Guest"]],
		["enabled", "=", 1],
		["username", "is", "set"],
	]
	or_filters = None
	limit = min(cint(page_length) or 10, 50)
	if names:
		filters.append(["username", "in", names[:50]])
	else:
		or_filters = [
			["full_name", "like", f"%{txt}%"],
			["username", "like", f"%{txt}%"],
		]

	results = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["username", "full_name", "user_image"],
		limit_page_length=limit,
		order_by="full_name asc",
	)

	return [
		{
			"value": r.username,
			"description": r.full_name or r.username,
			"label": r.full_name or r.username,
			"user_image": r.user_image,
		}
		for r in results
	]


@frappe.whitelist(methods=["GET"])
def get_assessment_authors(doctype: str, name: str) -> dict:
	"""The authors of one assessment with their names and avatars, and whether the
	caller may change them. Staff reach only: an enrolled learner gets nothing."""
	if not isinstance(doctype, str) or doctype not in ASSESSMENT_DOCTYPES:
		frappe.throw(_("Invalid assessment type"))
	if not isinstance(name, str) or not name:
		frappe.throw(_("Invalid assessment"))
	if not can_administer_assessment(doctype, name):
		frappe.throw(_("You do not have permission to view this assessment"), frappe.PermissionError)

	authors = stored_authors(doctype, name) or [frappe.db.get_value(doctype, name, "owner")]
	return {"authors": _author_rows(authors), "can_edit": can_author_assessment(doctype, name)}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_assessment_access(doctype: str, name: str) -> AssessmentAccess:
	"""Who an assessment is shared with, by username, for anyone who may read it."""
	_check_assessment_doctype(doctype)
	frappe.has_permission(doctype, "read", doc=name, throw=True)
	return get_access(doctype, name)


@frappe.whitelist(methods=["POST"])
def set_assessment_access(doctype: str, name: str, general_access: str, people: list) -> AssessmentAccess:
	"""Set an assessment's general access and replace its shares; for its authors,
	editors and Moderators. `people` holds `{username, access: "read" | "write"}`."""
	_check_assessment_doctype(doctype)
	return set_access(doctype, name, general_access, people)


def _check_assessment_doctype(doctype: str) -> None:
	if doctype not in ASSESSMENT_DOCTYPES:
		frappe.throw(_("Invalid assessment type"))


def _author_rows(authors: list[str]) -> list[dict]:
	"""Read through get_all so a reviewer needs no User read."""
	fields = ["name", "full_name", "user_image"]
	users = {user.name: user for user in frappe.get_all("User", {"name": ("in", authors)}, fields)}
	return [
		users.get(author) or {"name": author, "full_name": author, "user_image": None} for author in authors
	]


@frappe.whitelist(methods=["POST"])
def export_course_as_zip(course_name: str) -> None:
	"""Download the course as a ZIP, for System Managers."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	export_course_zip(course_name)


# POST only: frappe rolls back a GET request, and the rollback deletes the new File and its ZIP.
@frappe.whitelist(methods=["POST"])
def export_course_as_file(course_name: str) -> str:
	"""Export the course as a ZIP kept as a private File, and return its file_url, for a caller that
	cannot take a download. The File is attached to nothing, so only the exporter can open it."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	return export_course_zip(course_name, as_file=True)


@frappe.whitelist(methods=["POST"])
def upload_zip():
	"""Save a course archive (System Manager) or a SCORM package (course builders) as a private File.

	upload_file refuses a ZIP from anyone without desk access, which is every LMS
	role, so the people who build courses could not upload either."""
	frappe.only_for([*MODERATOR_ROLES, "Course Creator"])
	upload = frappe.request.files.get("file")
	if not upload or not (upload.filename or "").lower().endswith(".zip"):
		frappe.throw(_("Please upload a ZIP file."))

	content = read_upload_chunk(upload)
	if content is None:
		return None
	if not zipfile.is_zipfile(io.BytesIO(content)):
		frappe.throw(_("This file is not a valid ZIP archive."))

	# Inserted under the caller's own File permissions; File applies the size limit.
	file = frappe.get_doc(
		{"doctype": "File", "file_name": upload.filename, "is_private": 1, "content": content}
	).insert()
	return file.as_dict()


def read_upload_chunk(upload) -> bytes | None:
	"""Buffer one chunk as frappe.handler.upload_file does. Returns the whole file after the last chunk."""
	current_chunk = cint(frappe.form_dict.chunk_index)
	total_chunks = cint(frappe.form_dict.total_chunk_count) or 1
	total_file_size = cint(frappe.form_dict.total_file_size)
	check_upload_size(total_file_size)

	temp_path = get_chunk_temp_path(upload.filename)
	with temp_path.open("ab" if current_chunk > 0 else "wb") as f:
		f.seek(cint(frappe.form_dict.chunk_byte_offset))
		f.write(upload.stream.read())

	uploaded_size = temp_path.stat().st_size
	try:
		check_upload_size(uploaded_size)
	except MaxFileSizeReachedError:
		temp_path.unlink()
		raise

	if uploaded_size < total_file_size or current_chunk != total_chunks - 1:
		return None
	content = temp_path.read_bytes()
	temp_path.unlink()
	return content


# shortcut: copies frappe.handler.get_chunk_temp_path and frappe.storage.upload.check_declared_size,
# which Frappe before November 2026 lacks; call those once LMS requires a Frappe that has them.
def get_chunk_temp_path(filename: str) -> Path:
	"""Private buffer for an unfinished chunked upload, not shared across users."""
	key = hashlib.sha256(f"{frappe.session.user}:1:{filename}".encode()).hexdigest()[:32]
	return Path(get_files_path(f".temp-{key}", is_private=1))


def check_upload_size(size: int):
	max_file_size = get_max_file_size()
	if size > max_file_size:
		frappe.throw(
			_("File size exceeded the maximum allowed size of {0} MB").format(max_file_size / 1048576),
			exc=MaxFileSizeReachedError,
		)


@frappe.whitelist(methods=["POST"])
def import_course_from_zip(zip_file_path: str):
	"""`zip_file_path` is the file_url of a ZIP the caller uploaded, or may otherwise read.

	Returns the new course and the people it could not map to a user here."""
	frappe.only_for(Role.SYSTEM_MANAGER)
	zip_path = get_uploaded_zip_path(zip_file_path)
	return import_course_zip(os.path.relpath(zip_path, frappe.get_site_path()))


@frappe.whitelist(methods=["POST"])
def delete_category(category: str):
	"""Unlink a category from every course and batch, then delete it.

	LMS Course.category and LMS Batch.category are Link fields, so Frappe
	refuses to delete a category that is still in use. Clearing the references
	first keeps the two steps in one transaction.
	"""
	frappe.only_for(MODERATOR_ROLES)

	if not category or not isinstance(category, str):
		frappe.throw(_("Category is required."))

	if not frappe.db.exists("LMS Category", category):
		frappe.throw(_("Category {0} does not exist.").format(category))

	unlinked = {}
	for doctype in ("LMS Course", "LMS Batch"):
		names = frappe.get_all(doctype, filters={"category": category}, pluck="name")
		for name in names:
			frappe.db.set_value(doctype, name, "category", None)
		unlinked[doctype] = len(names)

	frappe.delete_doc("LMS Category", category)
	return unlinked


@frappe.whitelist(methods=["GET"])
def get_system_preferences() -> dict:
	"""The site language, time zone and the time zones to choose from."""
	from frappe.core.doctype.user.user import get_timezones

	return {
		"language": frappe.db.get_single_value("System Settings", "language"),
		"time_zone": frappe.db.get_single_value("System Settings", "time_zone"),
		"timezones": get_timezones().get("timezones", []),
	}


@frappe.whitelist(methods=["POST"])
def set_system_preferences(language: str | None = None, time_zone: str | None = None) -> None:
	"""Set the site language and time zone, for System Managers."""
	from frappe.core.doctype.user.user import get_timezones

	frappe.only_for("System Manager")

	if language:
		if not frappe.db.exists("Language", language):
			frappe.throw(_("{0} is not a valid language").format(language))
		frappe.db.set_single_value("System Settings", "language", language)

	if time_zone:
		if time_zone not in get_timezones().get("timezones", []):
			frappe.throw(_("{0} is not a valid timezone").format(time_zone))
		frappe.db.set_single_value("System Settings", "time_zone", time_zone)

	frappe.clear_cache()
