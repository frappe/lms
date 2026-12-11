"""Other people as learners may see them: names and images, never emails."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_email_address

from lms.lms.people import can_grade


def get_instructors(doctype: str, docname: str) -> list[frappe._dict]:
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
