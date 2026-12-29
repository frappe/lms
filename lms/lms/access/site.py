"""The site's own limits on who reads what: permission query scripts and User Permissions."""

import frappe
from frappe.database.query import Engine
from pypika.queries import QueryBuilder
from pypika.terms import Criterion


def get_site_conditions(doctype: str, query: QueryBuilder) -> list[Criterion]:
	"""What frappe.get_list adds besides role permissions: the hooks, the site's permission
	query scripts and the user's User Permissions. No Frappe branch offers a public function for
	this, so it drives Engine; test_site_conditions_use_engine_methods pins the names it relies on."""
	engine = Engine()
	engine.user = frappe.session.user
	engine.doctype = engine.permission_doctype = doctype
	engine.reference_doctype = None
	engine.ignore_user_permissions = False
	engine.query = query
	table = frappe.qb.DocType(doctype)
	return [
		*engine.get_permission_query_conditions(doctype, table),
		*engine.get_user_permission_conditions(doctype, table),
	]


def limit_to_visible_users(query: QueryBuilder) -> QueryBuilder:
	"""`query`, which reads User, without the users the site hides from the caller."""
	for condition in get_site_conditions("User", query):
		query = query.where(condition)
	return query
