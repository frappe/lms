"""Nudging one student by email."""

import frappe
from frappe import _

REMINDER_COOLDOWN_SECONDS = 24 * 60 * 60


def _reminder_member(doctype: str, enrollment: str, field: str, value: str, missing: str) -> str:
	member = frappe.db.get_value(doctype, {"name": enrollment, field: value}, "member")
	if not member:
		frappe.throw(missing, frappe.DoesNotExistError)
	return member


def _send_reminder(
	doctype: str, enrollment: str, member: str, title: str, route: str, up_next: str | None
) -> dict:
	# INCR is atomic: of two quick clicks only the one that reads 1 sends. A key
	# left without an expiry, e.g. by a crash after INCR, gets one on the next try.
	key = frappe.cache.make_key(f"lms:progress_reminder:{doctype}:{enrollment}")
	claims = frappe.cache.incr(key)
	if claims == 1 or frappe.cache.ttl(key) < 0:
		frappe.cache.expire(key, REMINDER_COOLDOWN_SECONDS)
	if claims > 1:
		frappe.throw(
			_("A reminder already went to this student in the last day."),
			title=_("Reminder already sent"),
		)
	full_name, username = frappe.db.get_value("User", member, ["full_name", "username"])
	student_name = full_name or username
	try:
		frappe.sendmail(
			recipients=frappe.utils.get_email_address(member),
			subject=_("Pick up where you left off in {0}").format(title),
			template="progress_reminder",
			args={
				"student_name": student_name,
				"sender_name": frappe.utils.get_fullname(frappe.session.user),
				"title": title,
				"route": route,
				"up_next": up_next,
			},
			header=[_("Keep going: {0}").format(title), "blue"],
		)
	except Exception:
		# No reminder went out, so the day's claim is not spent.
		frappe.cache.delete(key)
		raise
	return {"sent_to": student_name}
