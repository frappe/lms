import frappe

from lms import hooks
from lms.lms.learner_access import can_read, get_readable_list
from lms.tests.permission_fixtures import PermissionMatrixCase

# Doctypes whose list and has_permission differ on purpose.
KNOWN_DIFFERENCES = {
	"File": "Anyone may read a public file or folder; Frappe lists a learner only their own.",
	"LMS Certificate": "A published certificate is read by name; the list would name every certified learner.",
}


class TestListMatchesHasPermission(PermissionMatrixCase):
	"""Each rule is written twice, as has_permission and as SQL; both must name the same rows."""

	def differences(self, doctype: str, actor: str) -> dict[str, list[str]]:
		user = self.users[actor]
		names = frappe.get_all(doctype, pluck="name", limit=0)
		frappe.set_user(user)  # nosemgrep: frappe-setuser - test fixture
		try:
			listed = set(get_readable_list(doctype, pluck="name", limit=0))
			allowed = {name for name in names if can_read(doctype, name, user=user)}
		finally:
			frappe.set_user("Administrator")  # nosemgrep: frappe-setuser - test fixture
		return {"listed only": sorted(listed - allowed), "allowed only": sorted(allowed - listed)}

	def test_the_list_returns_the_rows_has_permission_reads(self):
		self.addCleanup(frappe.db.set_value, "LMS Certificate", self.certificate, "published", 0)
		# A course its author owns without being listed as an instructor, and a published certificate.
		owned = self._course("Owned", owner=self.users["other_creator"])
		self._outline(owned, "Owned")
		frappe.db.set_value("LMS Certificate", self.certificate, "published", 1)
		self._create_enrollment(self.users["enrolled"], owned)
		certificate = self._create_certificate(owned, self.users["enrolled"]).name
		frappe.db.set_value("LMS Certificate", certificate, "published", 0)

		doctypes = sorted(set(hooks.has_permission) & set(hooks.permission_query_conditions))
		differing = {}
		for doctype in doctypes:
			for actor in self.users:
				if any((found := self.differences(doctype, actor)).values()):
					differing.setdefault(doctype, {})[actor] = found
		self.assertEqual(
			{
				doctype: set(actors)
				for doctype, actors in differing.items()
				if doctype not in KNOWN_DIFFERENCES
			},
			{},
		)
		listed_only = {actor: found["listed only"] for actor, found in differing["LMS Certificate"].items()}
		self.assertFalse(any(listed_only.values()), listed_only)
		self.assertEqual(
			set(differing) & set(KNOWN_DIFFERENCES), set(KNOWN_DIFFERENCES), "a known difference is fixed"
		)
