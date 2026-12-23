import frappe
from pypika.terms import ExistsCriterion


def execute() -> None:
	"""Completed used to mean the slot had passed. It now means graded, so a Completed
	request with no Pass or Fail from its date on, and no certificate, awaits its result."""
	request = frappe.qb.DocType("LMS Certificate Request")
	evaluation = frappe.qb.DocType("LMS Certificate Evaluation")
	certificate = frappe.qb.DocType("LMS Certificate")
	graded = (
		frappe.qb.from_(evaluation)
		.select(evaluation.name)
		.where((evaluation.member == request.member) & (evaluation.course == request.course))
		.where(evaluation.status.isin(("Pass", "Fail")) & (evaluation.date >= request.date))
	)
	certified = (
		frappe.qb.from_(certificate)
		.select(certificate.name)
		.where((certificate.member == request.member) & (certificate.course == request.course))
	)
	(
		frappe.qb.update(request)
		.set(request.status, "Awaiting Result")
		.where(request.status == "Completed")
		.where(ExistsCriterion(graded).negate() & ExistsCriterion(certified).negate())
	).run()
