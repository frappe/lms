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
from frappe.utils import cint, get_files_path, validate_email_address

from lms.lms.course_archive import (
	get_assessment_map,
	get_file_md5,
	get_local_file_path,
	read_json_from_zip,
	sanitize_string,
	validate_archive,
	validate_zip_file,
)
from lms.lms.course_import_assets import create_assets
from lms.lms.people import EDITOR, GRADER, can_grade
from lms.lms.pricing import PRICE_FIELDS
from lms.lms.roles import MODERATOR_ROLES, Member, Role, get_user_by_email
from lms.lms.user import create_user as create_lms_user


def get_uploaded_zip_path(file_url):
	"""The path on disk of the uploaded course ZIP at file_url, if the caller may read it.

	Any File row naming this url exactly will do, as for Frappe's own /private/files route. A user
	who uploads bytes that are already stored gets a row under the earlier upload's url."""
	rows = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_folder": 0},
		fields=["name", "file_url"],
		order_by="creation asc",
	)
	matching = [frappe.get_doc("File", row.name) for row in rows if row.file_url == file_url]
	file_doc = next((doc for doc in matching if frappe.has_permission("File", "read", doc=doc)), None)
	if not file_doc:
		frappe.throw(_("Upload the course ZIP again and import it from there."), frappe.PermissionError)

	file_path = get_local_file_path(file_doc)
	if not file_path:
		frappe.throw(_("Invalid ZIP file"))
	# A row's owner can edit its content_hash, which decides whose url an upload of the same bytes
	# gets. Every row at this url must still describe the bytes on disk, the caller's own included.
	on_disk = get_file_md5(file_path)
	if any(doc.content_hash and doc.content_hash != on_disk for doc in matching):
		frappe.throw(
			_("This ZIP can't be imported. Ask your System Manager to check the file."),
			frappe.PermissionError,
		)
	return file_path


def import_course_zip(zip_file_path):
	zip_file_path = zip_file_path.lstrip("/")
	actual_path = frappe.get_site_path(zip_file_path)
	validate_zip_file(actual_path)

	with zipfile.ZipFile(actual_path, "r") as zip_file:
		validate_archive(zip_file)
		course_data = read_json_from_zip(zip_file, "course.json")
		if not course_data:
			frappe.throw(_("Invalid course ZIP: Missing course.json"))

		create_assets(zip_file)
		local_users, skipped_people = map_people(zip_file)
		course_doc = create_course_doc(course_data, local_users)
		chapter_docs = create_chapter_docs(zip_file, course_doc.name)
		create_assessment_docs(zip_file)
		create_lesson_docs(zip_file, course_doc.name, chapter_docs)
		save_course_structure(zip_file, course_doc, chapter_docs)
		return {"course": course_doc.name, "skipped_people": skipped_people}


class AmbiguousPersonError(frappe.ValidationError):
	pass


def get_identity(person, field):
	value = person.get(field)
	return value.strip() if isinstance(value, str) else ""


def get_local_user(person):
	"""The local user an exported person is, or None if none is.

	The email decides, so the same ID on the same site matches too. Otherwise a username or
	mobile number must point at one user, and not at someone with another email."""
	email = get_identity(person, "email")
	if email and (user := get_user_by_email(email, include_standard_users=True)):
		return user

	matches = {
		frappe.db.get_value("User", {field: value})
		for field in ("username", "mobile_no")
		if (value := get_identity(person, field))
	} - {None}
	if not matches:
		return None
	user = matches.pop()
	if matches or (email and frappe.db.get_value("User", user, "email")):
		raise AmbiguousPersonError
	return user


def read_people(zip_file):
	"""The instructors and the evaluator as the archive names them, and the evaluator alone."""
	people = read_json_from_zip(zip_file, "instructors.json")
	people = [person for person in people if isinstance(person, dict)] if isinstance(people, list) else []
	evaluator = read_json_from_zip(zip_file, "evaluator.json")
	if isinstance(evaluator, dict):
		# An archive from before identity records names the evaluator by its ID, then an email.
		evaluator.setdefault("email", evaluator.get("evaluator"))
		evaluator.setdefault("name", evaluator.get("evaluator"))
		people.append(evaluator)
		return people, evaluator
	return people, None


def map_people(zip_file):
	"""Each exported user ID to a local one, matching or creating users, and the people skipped."""
	local_users, skipped = {}, []
	people, evaluator = read_people(zip_file)
	for person in people:
		exported_id = person.get("name")
		if not isinstance(exported_id, str) or exported_id in local_users:
			continue
		try:
			local_users[exported_id] = get_local_user(person) or create_user(person, skipped)
		except AmbiguousPersonError:
			skipped.append(skipped_person(person, _("matches different users on this site")))
		except frappe.InvalidEmailAddressError:
			skipped.append(skipped_person(person, _("has no valid email to create a user with")))

	if evaluator and (user := local_users.get(evaluator["name"])):
		create_evaluator(user, evaluator)
	if skipped:
		frappe.log_error(title="Course import skipped people", message=frappe.as_json(skipped))
	return local_users, skipped


def skipped_person(person, reason):
	return {field: get_identity(person, field) for field in ("email", "username", "mobile_no")} | {
		"reason": reason
	}


def get_user_names(user):
	first_name = sanitize_string(user.get("first_name", ""), max_length=50)
	last_name = sanitize_string(user.get("last_name", ""), max_length=50)
	full_name = sanitize_string(user.get("full_name", ""), max_length=100)
	parts = full_name.split() if full_name else []
	return (
		first_name or (parts[0] if parts else "Imported"),
		last_name or (" ".join(parts[1:]) if len(parts) > 1 else None),
		full_name,
	)


def create_user(person, skipped):
	"""An LMS Instructor made from an exported person; returns the user ID.

	A username or mobile number another user holds is left empty and noted in `skipped`."""
	frappe.only_for(Role.SYSTEM_MANAGER, message=True)
	email = get_identity(person, "email")
	if not validate_email_address(email):
		raise frappe.InvalidEmailAddressError
	identity = {field: get_identity(person, field) for field in ("username", "mobile_no")}
	held = [field for field, value in identity.items() if value and frappe.db.exists("User", {field: value})]
	first_name, last_name, full_name = get_user_names(person)
	user = create_lms_user(
		email=email,
		first_name=first_name,
		last_name=last_name,
		full_name=full_name,
		user_image=person.get("user_image"),
		roles=["LMS Instructor"],
	)
	free = {field: value for field, value in identity.items() if value and field not in held}
	if free:
		user.update(free)
		user.save()
	if held:
		reason = _("added without {0}, which another user here holds").format(", ".join(held))
		skipped.append(skipped_person(person, reason))
	return user.name


def create_evaluator(user, evaluator):
	"""Make `user` an evaluator with the exported schedule, unless they have a schedule already."""
	if frappe.db.exists("Evaluator Schedule", user):
		return
	schedule = evaluator.get("schedule")
	frappe.get_doc(
		{
			"doctype": "Evaluator Schedule",
			"evaluator": user,
			"unavailable_from": evaluator.get("unavailable_from"),
			"unavailable_to": evaluator.get("unavailable_to"),
			"schedule": [
				{field: row.get(field) for field in ("day", "start_time", "end_time")}
				for row in (schedule if isinstance(schedule, list) else [])
				if isinstance(row, dict)
			],
		}
	).insert()
	# The insert needs the Moderator's Evaluator Schedule create, so this grant is theirs to make.
	Member(user).grant(Role.EVALUATOR)


def get_course_fields():
	return [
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
		"enforce_lesson_completion",
		"published_on",
		"category",
		"timezone",
		"paid_course",
		"paid_certificate",
		"course_price",
		"currency",
		"enable_country_prices",
		"enable_certification",
		"evaluation",
		"max_evaluations",
	]


def add_data_to_course(course_doc, course_data):
	for field in get_course_fields():
		if field in course_data:
			course_doc.set(field, course_data[field])
	# An export from before evaluation was its own switch sold only evaluated certificates.
	if course_data.get("paid_certificate") and "evaluation" not in course_data:
		course_doc.update({"enable_certification": 1, "evaluation": 1})
	for row in course_data.get("prices") or []:
		course_doc.append("prices", {field: row.get(field) for field in PRICE_FIELDS})


def add_instructors_to_course(course_doc, course_data, local_users):
	instructors = (local_users.get(row.get("instructor")) for row in course_data.get("instructors") or [])
	for instructor in dict.fromkeys(instructor for instructor in instructors if instructor):
		course_doc.append("instructors", {"instructor": instructor})


def verify_category(category_name):
	if category_name and not frappe.db.exists("LMS Category", category_name):
		category = frappe.new_doc("LMS Category")
		category.category = category_name
		category.insert(ignore_permissions=True)


def create_course_doc(course_data, local_users):
	course_doc = frappe.new_doc("LMS Course")
	add_instructors_to_course(course_doc, course_data, local_users)
	verify_category(course_data.get("category"))
	course_data.pop("instructors", None)
	course_data.pop("chapters", None)
	evaluator = course_data.pop("evaluator", None)
	grader = local_users.get(evaluator) if isinstance(evaluator, str) else None
	add_data_to_course(course_doc, course_data)
	if grader and can_grade(grader):
		editors = [{"member": row.instructor, "role": EDITOR} for row in course_doc.instructors]
		course_doc.set("people", [*editors, {"member": grader, "role": GRADER}])
	course_doc.insert(ignore_permissions=True)
	return course_doc


def exclude_meta_fields(data):
	meta_fields = ["name", "owner", "creation", "created_by", "modified", "modified_by", "docstatus"]
	return {k: v for k, v in data.items() if k not in meta_fields}


def create_chapter_docs(zip_file, course_name):
	chapter_docs = []
	for file in zip_file.namelist():
		if file.startswith("chapters/") and file.endswith(".json"):
			chapter_data = read_json_from_zip(zip_file, file)
			chapter_data = exclude_meta_fields(chapter_data)
			if chapter_data:
				chapter_doc = frappe.new_doc("Course Chapter")
				chapter_data.pop("lessons", None)
				drop_scorm_fields(chapter_data)
				chapter_doc.update(chapter_data)
				chapter_doc.course = course_name
				chapter_doc.insert(ignore_permissions=True)
				chapter_docs.append(chapter_doc)
	return chapter_docs


def drop_scorm_fields(chapter_data):
	"""The archive holds no SCORM package, only paths into the source site's, so an imported chapter arrives without one."""
	for field in (
		"is_scorm_package",
		"scorm",
		"scorm_package",
		"scorm_package_path",
		"manifest_file",
		"launch_file",
	):
		chapter_data.pop(field, None)


def get_chapter_name_for_lesson(zip_file, lesson_data, chapter_docs):
	for file in zip_file.namelist():
		if file.startswith("chapters/") and file.endswith(".json"):
			chapter_data = read_json_from_zip(zip_file, file)
			if chapter_data.get("name") == lesson_data.get("chapter"):
				title = chapter_data.get("title")
				chapter_doc = next((c for c in chapter_docs if c.title == title), None)
				if chapter_doc:
					return chapter_doc.name
	return None


def get_assessment_title(zip_file, assessment_name, assessment_type):
	assessment_map = get_assessment_map()
	doctype = "_".join(assessment_map.get(assessment_type).lower().split(" "))
	assessment_name = "_".join(assessment_name.split(" "))
	file_name = f"assessments/{doctype}_{assessment_name}.json"
	assessment_data = read_json_from_zip(zip_file, file_name)
	return assessment_data.get("title") if assessment_data else None


def replace_assessment_names(zip_file, content):
	assessment_types = ["quiz", "assignment", "program"]
	try:
		content = json.loads(content)
	except (TypeError, ValueError):
		return content
	if not isinstance(content, dict):
		return json.dumps(content, ensure_ascii=False)
	for block in content.get("blocks") or []:
		# Raw iteration (this mutates data in place and re-dumps, so it can't go through
		# get_editorjs_blocks); guard the same shape the helper does.
		if not isinstance(block, dict) or not isinstance(block.get("data"), dict):
			continue
		data = block["data"]
		if block.get("type") in assessment_types:
			data_field = "exercise" if block.get("type") == "program" else block.get("type")
			assessment_name = data.get(data_field)
			assessment_title = get_assessment_title(zip_file, assessment_name, block.get("type"))
			doctype = get_assessment_map().get(block.get("type"))
			current_assessment_name = frappe.db.get_value(doctype, {"title": assessment_title}, "name")
			if current_assessment_name:
				data[data_field] = current_assessment_name
	return json.dumps(content, ensure_ascii=False)


def replace_assets(content):
	content = json.loads(content)
	for block in content.get("blocks", []):
		if block.get("type") == "upload":
			asset_url = block.get("data", {}).get("file_url")
			if asset_url:
				asset_name = asset_url.split("/")[-1]
				current_asset_url = frappe.db.get_value("LMS Asset", {"file_name": asset_name}, "file_url")
				if current_asset_url:
					block["data"]["url"] = current_asset_url


def replace_values_in_content(zip_file, content):
	return replace_assessment_names(zip_file, content)
	# replace_assets(content)


def create_lesson_docs(zip_file, course_name, chapter_docs):
	lesson_docs = []
	for file in zip_file.namelist():
		if file.startswith("lessons/") and file.endswith(".json"):
			lesson_data = read_json_from_zip(zip_file, file)
			lesson_data = exclude_meta_fields(lesson_data)
			if lesson_data:
				lesson_doc = frappe.new_doc("Course Lesson")
				lesson_doc.update(lesson_data)
				lesson_doc.course = course_name
				lesson_doc.chapter = get_chapter_name_for_lesson(zip_file, lesson_data, chapter_docs)
				lesson_doc.content = (
					replace_values_in_content(zip_file, lesson_doc.content) if lesson_doc.content else None
				)
				lesson_doc.insert(ignore_permissions=True)
				lesson_docs.append(lesson_doc)
	return lesson_docs


def drop_source_site_authors(data):
	"""An imported row answers to whoever imported it, not to the site it came from.

	`authors` names Users, and the export serialises those child rows. Carried
	across, the Link either does not resolve here -- LinkValidationError out of
	insert(), so no part of the course arrives -- or resolves to an unrelated
	account that happens to share the email, handing it write on content it never
	made while the importer who owns the row cannot edit it. Dropped, the
	AuthoredDocument seed names the importer, the same as for any other new row.
	"""
	data.pop("authors", None)


def create_question_doc(zip_file, file):
	question_data = read_json_from_zip(zip_file, file)
	if question_data:
		drop_source_site_authors(question_data)
		doc = frappe.new_doc("LMS Question")
		doc.update(question_data)
		doc.insert(ignore_permissions=True)


def add_questions_to_quiz(quiz_doc, questions):
	for question in questions:
		question_detail = question["question_detail"]
		question_name = frappe.db.get_value("LMS Question", {"question": question_detail}, "name")
		if question_name:
			quiz_doc.append("questions", {"question": question_name})


def create_supporting_docs(zip_file):
	for file in zip_file.namelist():
		if file.startswith("assessments/questions/") and file.endswith(".json"):
			create_question_doc(zip_file, file)


def is_assessment_file(file):
	return (
		file.startswith("assessments/")
		and file.endswith(".json")
		and not file.startswith("assessments/questions/")
		and not file.startswith("assessments/test_cases/")
	)


def build_assessment_doc(assessment_data):
	doctype = assessment_data.get("doctype")
	if doctype not in ("LMS Quiz", "LMS Assignment", "LMS Programming Exercise"):
		return
	if frappe.db.exists(doctype, assessment_data.get("name")):
		return

	questions = assessment_data.pop("questions", [])
	test_cases = assessment_data.pop("test_cases", [])
	drop_source_site_authors(assessment_data)
	doc = frappe.new_doc(doctype)
	doc.update(assessment_data)

	if doctype == "LMS Quiz":
		add_questions_to_quiz(doc, questions)
	elif doctype == "LMS Programming Exercise":
		for row in test_cases:
			doc.append(
				"test_cases",
				{
					"input": row["input"],
					"expected_output": row["expected_output"],
					"hidden": row.get("hidden", 0),
				},
			)

	doc.insert(ignore_permissions=True)


def create_main_assessment_docs(zip_file):
	for file in zip_file.namelist():
		if not is_assessment_file(file):
			continue
		assessment_data = read_json_from_zip(zip_file, file)
		if not assessment_data:
			continue
		assessment_data.pop("lesson", None)
		assessment_data.pop("course", None)
		build_assessment_doc(assessment_data)


def create_assessment_docs(zip_file):
	create_supporting_docs(zip_file)
	create_main_assessment_docs(zip_file)


def get_lesson_title(zip_file, lesson_name):
	for file in zip_file.namelist():
		if file.startswith("lessons/") and file.endswith(".json"):
			lesson_data = read_json_from_zip(zip_file, file)
			if lesson_data.get("name") == lesson_name:
				return lesson_data.get("title")
	return None


def add_lessons_to_chapters(zip_file, course_name, chapter_docs):
	for file in zip_file.namelist():
		if file.startswith("chapters/") and file.endswith(".json"):
			chapter_data = read_json_from_zip(zip_file, file)
			chapter_doc = next((c for c in chapter_docs if c.title == chapter_data.get("title")), None)
			if not chapter_doc:
				continue
			for lesson in chapter_data.get("lessons", []):
				lesson_title = get_lesson_title(zip_file, lesson["lesson"])
				lesson_name = frappe.db.get_value(
					"Course Lesson", {"title": lesson_title, "course": course_name}, "name"
				)
				if lesson_name:
					chapter_doc.append("lessons", {"lesson": lesson_name})
			chapter_doc.save(ignore_permissions=True)


def add_chapter_to_course(course_doc, chapter_docs):
	course_doc.reload()
	for chapter_doc in chapter_docs:
		course_doc.append("chapters", {"chapter": chapter_doc.name})
	course_doc.save(ignore_permissions=True)


def save_course_structure(zip_file, course_doc, chapter_docs):
	add_chapter_to_course(course_doc, chapter_docs)
	add_lessons_to_chapters(zip_file, course_doc.name, chapter_docs)


@frappe.whitelist(methods=["POST"])
def upload_zip():
	"""Save a course archive (System Manager) or a SCORM package (course builders) as a private File.

	upload_file refuses a ZIP from anyone without desk access, which is every LMS
	role, so the people who build courses could not upload either."""
	frappe.only_for([*MODERATOR_ROLES, "LMS Instructor"])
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
