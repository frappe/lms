import frappe

from lms.lms.people import EDITOR, LIVE_CLASS_CONDUCTOR
from lms.lms.roles import Member, Role

# What an evaluator could make before batches moved to instructors.
CREATED_DOCTYPES = (
	"LMS Batch",
	"LMS Batch Enrollment",
	"LMS Coupon",
	"LMS Live Class",
	"LMS Quiz",
	"LMS Assignment",
	"LMS Programming Exercise",
)


def execute():
	"""Evaluators who run a batch or made batch or assessment records keep that work as instructors."""
	evaluators = frappe.get_all(
		"Has Role", {"role": Role.EVALUATOR, "parenttype": "User"}, pluck="parent", distinct=True
	)
	granted = sorted(user for user in evaluators if not Member(user).is_instructor and runs_batch_work(user))
	for user in granted:
		Member(user).grant(Role.INSTRUCTOR)
	print(f"Gave {Role.INSTRUCTOR} to {len(granted)} evaluators: {', '.join(granted) or 'none'}")


def runs_batch_work(user: str) -> bool:
	return bool(
		frappe.db.exists(
			"LMS Role Assignment",
			{"parenttype": "LMS Batch", "member": user, "role": ("in", (EDITOR, LIVE_CLASS_CONDUCTOR))},
		)
		or any(frappe.db.exists(doctype, created_by(doctype, user)) for doctype in CREATED_DOCTYPES)
	)


def created_by(doctype: str, user: str) -> dict:
	# A self-enrolment is not batch work.
	if doctype == "LMS Batch Enrollment":
		return {"owner": user, "member": ("!=", user)}
	return {"owner": user}
