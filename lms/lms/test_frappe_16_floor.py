"""Learning on version-16 loads on Frappe 16.54.0, the first with rate limits for each user
(see pyproject.toml), so it must not need what later releases added."""

import re
from pathlib import Path

from frappe.tests import UnitTestCase

APP = Path(__file__).resolve().parents[1]
# frappe.utils got these in 16.62.0. lms.lms.user_emails holds Learning's copies.
USER_EMAIL_HELPERS = (
	"get_email_address",
	"get_email_addresses",
	"get_mail_sender",
	"get_user_by_email",
	"get_user_display_id",
)
FRAPPE_UTILS_IMPORT = re.compile(r"^from frappe\.utils import (\([^)]*\)|[^\n]+)", re.MULTILINE)
# The one module that loads Flow at import. Only the AI course code reaches it.
FLOW_MODULE = "lms/ai/tools.py"


def sources() -> list[tuple[str, str]]:
	return [
		(str(path.relative_to(APP)), path.read_text())
		for path in APP.rglob("*.py")
		if "node_modules" not in path.parts
		and not path.name.startswith("test_")
		and "tests" not in path.parts
	]


class TestFrappe16Floor(UnitTestCase):
	def test_no_whitelist_passes_rate_limit(self):
		# frappe.whitelist takes rate_limit only from 16.66.0, and a module that passes it fails to load before.
		found = [name for name, text in sources() if re.search(r"whitelist\([^)]*rate_limit", text)]
		self.assertEqual(found, [])

	def test_user_email_helpers_come_from_learning(self):
		found = []
		for name, text in sources():
			for imported in FRAPPE_UTILS_IMPORT.findall(text):
				names = {part.strip() for part in imported.strip("()").split(",")}
				if names.intersection(USER_EMAIL_HELPERS):
					found.append(name)
			if re.search(rf"frappe\.utils\.({'|'.join(USER_EMAIL_HELPERS)})\(", text):
				found.append(name)
		self.assertEqual(found, [])

	def test_flow_loads_only_inside_functions(self):
		# Flow came with Frappe 16.60.0. A top-level import would stop the module loading before that.
		at_top = re.compile(r"^(from|import) (frappe\.flow|lms\.lms\.ai\.tools)\b", re.MULTILINE)
		found = [name for name, text in sources() if at_top.search(text) and not name.endswith(FLOW_MODULE)]
		self.assertEqual(found, [])
