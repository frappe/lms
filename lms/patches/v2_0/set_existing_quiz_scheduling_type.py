import frappe


def execute():
	frappe.db.sql(
		"""
		update `tabLMS Quiz`
		set scheduling_type = 'Fixed'
		where enable_scheduling = 1 and (scheduling_type is null or scheduling_type = '')
		"""
	)
