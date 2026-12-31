import frappe


def execute():
	"""Job posters read applications through LMS methods now. The read share each application
	gave its job's poster let them read the applicant's user ID as well. Shares made by hand stay."""
	share = frappe.qb.DocType("DocShare")
	application = frappe.qb.DocType("LMS Job Application")
	job = frappe.qb.DocType("Job Opportunity")
	shares = (
		frappe.qb.from_(share)
		.join(application)
		.on(application.name == share.share_name)
		.join(job)
		.on((job.name == application.job) & (job.owner == share.user))
		.where(share.share_doctype == "LMS Job Application")
		.select(share.name)
	).run(pluck=True)
	frappe.db.delete("DocShare", {"name": ("in", shares)})
