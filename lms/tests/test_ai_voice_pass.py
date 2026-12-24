import time
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import frappe

from lms.lms.ai import transcripts, tts, voice
from lms.tests.test_helpers import BaseTestUtils

CLOUD_SITE = "acme.m.frappe.cloud"


def reply(status=200, json=None, content=b""):
	response = MagicMock(status_code=status, ok=status < 400, content=content, text="")
	response.json.return_value = json or {}
	return response


@contextmanager
def site(name=CLOUD_SITE, **conf):
	"""This site under another name, with only the given voice settings in its config."""
	with patch.object(frappe.local, "site", name), patch.dict(frappe.conf):
		for key in ("lms_local_tts_url", "lms_voice_token"):
			frappe.conf.pop(key, None)
		frappe.conf.update(conf)
		yield


class TestVoiceServer(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.cache.delete_value(voice.PASS_KEY)
		frappe.cache.delete_value(voice.USED_KEY)
		self.addCleanup(frappe.cache.delete_value, voice.PASS_KEY)
		self.addCleanup(frappe.cache.delete_value, voice.USED_KEY)

	def test_the_hourly_job_renews_a_pass_before_it_ends_on_a_site_that_uses_voice(self):
		frappe.cache.set_value(voice.USED_KEY, 1)
		frappe.cache.set_value(voice.PASS_KEY, {"pass": "old", "expires_at": time.time() + 60})
		with site(), patch.object(voice, "renew_pass") as renew:
			voice.keep_pass_fresh()
		renew.assert_called_once()

	def test_a_renewal_sends_the_pass_the_site_still_holds(self):
		frappe.cache.set_value(voice.PASS_KEY, {"pass": "held-pass", "expires_at": time.time() + 600})
		with (
			site(),
			patch.object(voice.requests, "post", return_value=reply(status=429)) as post,
			patch.object(frappe, "log_error"),
		):
			voice.renew_pass()
		self.assertEqual(post.call_args.kwargs["headers"], {"Authorization": "Bearer held-pass"})

	def test_the_hourly_job_leaves_a_fresh_pass_and_sites_without_voice_alone(self):
		frappe.cache.set_value(voice.PASS_KEY, {"pass": "p", "expires_at": time.time() + 10**5})
		with site(), patch.object(voice, "renew_pass") as renew:
			voice.keep_pass_fresh()
			frappe.cache.set_value(voice.USED_KEY, 1)
			voice.keep_pass_fresh()
		renew.assert_not_called()

	def test_frappe_cloud_sites_use_frappes_voice_server(self):
		for name in (CLOUD_SITE, "school.bom.frappe.cloud", "old.erpnext.com", "hr.frappehr.com"):
			with site(name):
				self.assertEqual(voice.server_url(), voice.DEFAULT_SERVER)
				self.assertEqual(transcripts.speech_service(), "local")
				self.assertIn("local", tts.providers())

	def test_other_sites_have_no_voice_server_unless_they_name_one(self):
		with site("learning.example.com"):
			self.assertIsNone(voice.server_url())
		with site("learning.example.com", lms_local_tts_url="https://voice.example.com/"):
			self.assertEqual(voice.server_url(), "https://voice.example.com")

	def test_a_site_with_a_hosted_voice_keeps_it(self):
		for key in voice.HOSTED_KEYS:
			with site(**{key: "key"}):
				self.assertIsNone(voice.server_url())

	def test_a_server_of_the_sites_own_without_a_secret_gets_no_pass(self):
		with (
			site(lms_local_tts_url="http://127.0.0.1:8765"),
			patch.object(voice.requests, "post", return_value=reply(content=b"ok")) as post,
		):
			voice.post("/tts", json={}, timeout=5)
		post.assert_called_once()
		self.assertEqual(post.call_args.args[0], "http://127.0.0.1:8765/tts")
		self.assertNotIn("Authorization", post.call_args.kwargs["headers"])

	def test_a_web_request_asks_for_a_pass_in_the_background(self):
		# The server calls the site back while it waits: a web worker must not be the one waiting.
		with (
			site(),
			patch.object(frappe.local, "request", MagicMock(), create=True),
			patch.object(voice.requests, "post") as post,
			patch.object(frappe, "enqueue") as enqueue,
			self.assertRaises(voice.VoiceNotReady),
		):
			voice.post("/tts", json={}, timeout=5)
		post.assert_not_called()
		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.args[0], "lms.lms.ai.voice.renew_pass")

	def test_a_pass_near_its_end_is_renewed_while_still_used(self):
		frappe.cache.set_value(voice.PASS_KEY, {"pass": "old-pass", "expires_at": time.time() + 600})
		with (
			site(),
			patch.object(frappe.local, "request", MagicMock(), create=True),
			patch.object(voice.requests, "post", return_value=reply(content=b"ok")) as post,
			patch.object(frappe, "enqueue") as enqueue,
		):
			voice.post("/tts", json={}, timeout=5)
		enqueue.assert_called_once()
		self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer old-pass")

	def test_an_empty_setting_turns_voice_off_on_frappe_cloud(self):
		with site(lms_local_tts_url=""):
			self.assertIsNone(voice.server_url())
			self.assertNotIn("local", tts.providers())

	def test_a_code_is_confirmed_once(self):
		# nosemgrep: frappe-cache-breaks-multitenancy - the same site-prefixed key voice.py sets
		frappe.cache.set(voice._code_key("abc123"), 1, ex=60)
		self.assertTrue(voice.confirm_code("abc123"))
		self.assertFalse(voice.confirm_code("abc123"))
		self.assertFalse(voice.confirm_code("never-sent"))

	def test_a_code_must_be_plain_text(self):
		# nosemgrep: frappe-cache-breaks-multitenancy - the same site-prefixed key voice.py sets
		frappe.cache.set(voice._code_key("abc123"), 1, ex=60)
		self.assertFalse(voice.confirm_code(["!=", ""]))
		self.assertFalse(voice.confirm_code("abc*"))
		self.assertTrue(voice.confirm_code("abc123"))

	def test_a_site_gets_a_pass_once_and_speaks_with_it(self):
		calls = []

		def server(url, json=None, headers=None, **kwargs):
			calls.append(url)
			if url.endswith("/pass"):
				# The server calls the site back, which confirms the code it just sent.
				self.assertEqual(json["site"], CLOUD_SITE)
				self.assertTrue(voice.confirm_code(json["code"]))
				return reply(json={"pass": "site-pass", "expires_in": 86400})
			self.assertEqual(headers["Authorization"], "Bearer site-pass")
			return reply(content=b"RIFF")

		with site(), patch.object(voice.requests, "post", side_effect=server):
			for text in ("Hello there.", "Hello again."):
				self.assertEqual(tts._local(text, "af_heart", 1.0), (b"RIFF", "audio/wav"))
		pass_url = f"{voice.DEFAULT_SERVER}/pass"
		tts_url = f"{voice.DEFAULT_SERVER}/tts"
		self.assertEqual(calls, [pass_url, tts_url, tts_url])

	def test_a_refused_pass_is_replaced_once(self):
		passes = iter(["old-pass", "new-pass"])
		seen = []

		def server(url, json=None, headers=None, **kwargs):
			if url.endswith("/pass"):
				return reply(json={"pass": next(passes), "expires_in": 86400})
			seen.append(headers["Authorization"])
			return reply(401) if headers["Authorization"] == "Bearer old-pass" else reply(content=b"ok")

		with site(), patch.object(voice.requests, "post", side_effect=server):
			response = voice.post("/stt", data=b"audio", headers={"X-Hint": "x"}, timeout=5)
		self.assertEqual(response.content, b"ok")
		self.assertEqual(seen, ["Bearer old-pass", "Bearer new-pass"])

	def test_a_site_with_its_own_secret_sends_that(self):
		with (
			site(lms_local_tts_url="https://voice.example.com", lms_voice_token="secret"),
			patch.object(voice.requests, "post", return_value=reply(content=b"ok")) as post,
		):
			voice.post("/tts", json={}, timeout=5)
		post.assert_called_once()
		self.assertEqual(post.call_args.args[0], "https://voice.example.com/tts")
		self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer secret")

	def test_a_refused_pass_request_says_so(self):
		with (
			site(),
			patch.object(voice.requests, "post", return_value=reply(403)),
			patch.object(frappe, "log_error") as log_error,
			self.assertRaises(voice.VoiceNotReady),
		):
			voice.post("/tts", json={}, timeout=5)
		log_error.assert_called_once()
		self.assertIsNone(frappe.cache.get_value(voice.PASS_KEY))
