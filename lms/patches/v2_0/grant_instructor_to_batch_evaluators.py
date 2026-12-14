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


def execute() -> None:
	"""Evaluators who run a batch or made batch or assessment records keep that work as instructors."""
	evaluators = frappe.get_all(
		"Has Role", {"role": Role.EVALUATOR, "parenttype": "User"}, pluck="parent", distinct=True
	)
	candidates = [user for user in evaluators if not Member(user).is_instructor]
	granted = sorted(get_batch_workers(candidates))
	for user in granted:
		Member(user).grant(Role.INSTRUCTOR)
	print(f"Gave {Role.INSTRUCTOR} to {len(granted)} evaluators: {', '.join(granted) or 'none'}")


def get_batch_workers(users: list[str]) -> set[str]:
	"""Those of `users` who run a batch or made batch or assessment records: one query a doctype."""
	if not users:
		return set()
	workers = set(
		frappe.get_all(
			"LMS Role Assignment",
			{
				"parenttype": "LMS Batch",
				"member": ("in", users),
				"role": ("in", (EDITOR, LIVE_CLASS_CONDUCTOR)),
			},
			pluck="member",
			distinct=True,
		)
	)
	for doctype in CREATED_DOCTYPES:
		table = frappe.qb.DocType(doctype)
		condition = table.owner.isin(users)
		if doctype == "LMS Batch Enrollment":
			# A self-enrolment is not batch work.
			condition &= table.owner != table.member
		workers.update(frappe.qb.from_(table).select(table.owner).distinct().where(condition).run(pluck=True))
	return workers
