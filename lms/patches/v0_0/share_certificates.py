import frappe


def execute() -> None:
	certificates = frappe.get_all("LMS Certificate", fields=["member", "name"])

	for certificate in certificates:
		if not frappe.db.exists(
			"DocShare",
			{
				"share_doctype": "LMS Certificate",
				"share_name": certificate.name,
				"user": certificate.member,
			},
		):
			share = frappe.get_doc(
				{
					"doctype": "DocShare",
					"user": certificate.member,
					"share_doctype": "LMS Certificate",
					"share_name": certificate.name,
					"read": 1,
				}
			)
			# nosemgrep: lms-unjustified-ignore-permissions - patch, runs as Administrator
			share.save(ignore_permissions=True)
