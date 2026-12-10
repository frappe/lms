from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from lms.patches.v2_0 import remove_ask_lumi_agent

AGENT = remove_ask_lumi_agent.AGENT


class TestRemoveAskLumi(IntegrationTestCase):
	"""Ask Lumi is gone: its Flow agent goes where nobody used it, and stays where learners chatted."""

	def _run(self, agent: bool, chats: bool):
		def exists(doctype, filters=None, *args, **kwargs):
			return {"Flow Agent": agent, "Flow Session": chats}.get(doctype, False)

		with (
			patch.object(frappe.db, "exists", side_effect=exists),
			patch.object(frappe, "delete_doc") as deleted,
		):
			remove_ask_lumi_agent.execute()
		return deleted

	def test_an_unused_agent_is_deleted(self):
		deleted = self._run(agent=True, chats=False)
		deleted.assert_called_once()
		self.assertEqual(deleted.call_args.args, ("Flow Agent", AGENT))

	def test_an_agent_with_chats_is_kept(self):
		self._run(agent=True, chats=True).assert_not_called()

	def test_a_site_without_the_agent_has_nothing_to_do(self):
		self._run(agent=False, chats=False).assert_not_called()
