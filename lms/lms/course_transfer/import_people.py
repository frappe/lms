"""Matching the people in an imported course to this site's users."""

import zipfile
from typing import Any

import frappe
from frappe import _
from frappe.utils import validate_email_address

from lms.lms.course_transfer.archive import read_json_from_zip, sanitize_string
from lms.lms.roles import Member, Role, get_user_by_email
from lms.lms.users.signup import create_user as create_lms_user


class AmbiguousPersonError(frappe.ValidationError):
	pass


def get_identity(person: dict[str, Any], field: str) -> str:
	value = person.get(field)
	return value.strip() if isinstance(value, str) else ""


def get_local_user(person: dict[str, Any]) -> str | None:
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


def read_people(zip_file: zipfile.ZipFile) -> tuple:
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


def map_people(zip_file: zipfile.ZipFile) -> tuple:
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


def skipped_person(person: dict, reason: str) -> dict:
	return {field: get_identity(person, field) for field in ("email", "username", "mobile_no")} | {
		"reason": reason
	}


def get_user_names(user: dict) -> tuple[str, str | None, str]:
	first_name = sanitize_string(user.get("first_name", ""), max_length=50)
	last_name = sanitize_string(user.get("last_name", ""), max_length=50)
	full_name = sanitize_string(user.get("full_name", ""), max_length=100)
	parts = full_name.split() if full_name else []
	return (
		first_name or (parts[0] if parts else "Imported"),
		last_name or (" ".join(parts[1:]) if len(parts) > 1 else None),
		full_name,
	)


def create_user(person: dict, skipped: list[dict]) -> str:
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


def create_evaluator(user: str, evaluator: str) -> None:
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
