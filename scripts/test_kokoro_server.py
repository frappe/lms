"""Tests for the voice server's passes and limits. They need no speech models:

python3 -m unittest scripts/test_kokoro_server.py
"""

import importlib.util
import json
import os
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import MagicMock, patch

HERE = pathlib.Path(__file__).parent
SITE = "acme.m.frappe.cloud"


def load_server(**env):
	"""The server module with these settings, loaded fresh, since it reads them on import."""
	settings = {"LMS_VOICE_SIGNING_KEY": "test-key", "LMS_VOICE_TOKEN": "", "LMS_VOICE_LIMIT": "3"}
	settings.update(env)
	with patch.dict(os.environ, settings):
		spec = importlib.util.spec_from_file_location("kokoro_server_under_test", HERE / "kokoro_server.py")
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	module.usage = module.Usage(pathlib.Path(tempfile.mkdtemp()) / "usage.jsonl")
	module.synthesize = lambda text, voice, speed=1.0: b"RIFF" + text.encode()
	return module


class TestPasses(unittest.TestCase):
	def setUp(self):
		self.server = load_server()

	def test_a_pass_names_its_site_until_it_expires(self):
		token = self.server.make_pass(SITE, 1000)
		self.assertEqual(self.server.read_pass(token, 1000), SITE)
		self.assertIsNone(self.server.read_pass(token, 1000 + self.server.PASS_SECONDS))

	def test_a_changed_pass_is_refused(self):
		claims, _, signature = self.server.make_pass(SITE, 1000).partition(".")
		other = self.server.make_pass("other.m.frappe.cloud", 1000).partition(".")[0]
		self.assertIsNone(self.server.read_pass(f"{other}.{signature}", 1000))
		self.assertIsNone(self.server.read_pass(f"{claims}.{'0' * 64}", 1000))
		self.assertIsNone(self.server.read_pass("not a pass é", 1000))

	def test_a_pass_from_another_signing_key_is_refused(self):
		token = load_server(LMS_VOICE_SIGNING_KEY="other-key").make_pass(SITE, 1000)
		self.assertIsNone(self.server.read_pass(token, 1000))

	def test_only_frappe_cloud_names_count(self):
		for site in (SITE, "school.bom.frappe.cloud", "old.erpnext.com", "hr.frappehr.com"):
			self.assertTrue(self.server.is_cloud_site(site), site)
		for site in (
			"frappe.cloud.evil.com",
			"evilfrappe.cloud",
			"acme.frappe.cloud/x",
			"acme.frappe.cloud:8000",
			"127.0.0.1",
			"",
		):
			self.assertFalse(self.server.is_cloud_site(site), site)

	def test_the_site_must_say_yes(self):
		for body, expected in ((b'{"message": true}', True), (b'{"message": false}', False), (b"[]", False)):
			response = MagicMock()
			response.__enter__.return_value.read.return_value = body
			with patch.object(self.server._opener, "open", return_value=response) as opened:
				self.assertIs(self.server.site_confirms(SITE, "abc123"), expected)
			url = opened.call_args.args[0]
			self.assertEqual(url, f"https://{SITE}/api/method/lms.lms.ai.voice.confirm_code?code=abc123")

	def test_an_unreachable_site_does_not_confirm(self):
		with patch.object(self.server._opener, "open", side_effect=urllib.error.URLError("down")):
			self.assertFalse(self.server.site_confirms(SITE, "abc123"))

	def test_redirects_stay_on_https(self):
		handler = self.server._HttpsOnly()
		request = urllib.request.Request(f"https://{SITE}/api/method/x")
		with self.assertRaises(urllib.error.HTTPError):
			handler.redirect_request(request, None, 301, "Moved", {}, "http://acme.example.com/x")
		moved = handler.redirect_request(request, None, 301, "Moved", {}, "https://acme.example.com/x")
		self.assertEqual(moved.full_url, "https://acme.example.com/x")


class TestUsage(unittest.TestCase):
	def setUp(self):
		self.server = load_server()
		self.usage = self.server.usage

	def test_a_site_stops_at_its_hourly_limit_and_starts_again_next_hour(self):
		hour = 3600 * 1000
		self.assertEqual([self.usage.allow_call(SITE, hour) for _ in range(4)], [True, True, True, False])
		self.assertTrue(self.usage.allow_call("other.m.frappe.cloud", hour))
		self.assertTrue(self.usage.allow_call(SITE, hour + 3600))

	def test_the_operator_is_counted_but_not_limited(self):
		self.assertTrue(all(self.usage.allow_call("token", 0) for _ in range(10)))

	def test_each_finished_hour_is_written_as_counts(self):
		for _ in range(2):
			self.usage.allow_call(SITE, 0)
		self.usage.allow_call(SITE, 3600)
		rows = [json.loads(line) for line in self.usage.log.read_text().splitlines()]
		self.assertEqual(rows, [{"hour": "1970-01-01T00:00Z", "site": SITE, "calls": 2}])

	def test_pass_requests_are_few(self):
		allowed = [self.usage.allow_pass(SITE, "1.2.3.4", 0) for _ in range(self.server.PASSES_PER_SITE + 1)]
		self.assertFalse(allowed[-1])
		self.assertTrue(self.usage.allow_pass("other.m.frappe.cloud", "1.2.3.4", 0))

	def test_an_address_that_keeps_failing_is_stopped_but_not_others(self):
		for _ in range(self.server.FAILED_PASSES_PER_ADDRESS):
			self.usage.pass_failed("6.6.6.6", 0)
		self.assertFalse(self.usage.allow_pass(SITE, "6.6.6.6", 0))
		self.assertTrue(self.usage.allow_pass(SITE, "1.2.3.4", 0))

	def test_a_named_site_can_have_a_higher_limit(self):
		server = load_server(LMS_VOICE_SITE_LIMITS=f"{SITE}=5, broken, x=y")
		self.assertEqual(server.SITE_LIMITS, {SITE: 5})
		self.assertEqual(sum(server.usage.allow_call(SITE, 0) for _ in range(7)), 5)


class TestRequests(unittest.TestCase):
	"""The server itself, on a free local port, with speech stubbed out."""

	def start(self, **env):
		self.server = load_server(**env)
		httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.server.Handler)
		threading.Thread(target=httpd.serve_forever, daemon=True).start()
		self.addCleanup(httpd.server_close)
		self.addCleanup(httpd.shutdown)
		self.base = f"http://127.0.0.1:{httpd.server_port}"

	def post(self, path, payload, token=None):
		request = urllib.request.Request(
			self.base + path,
			data=json.dumps(payload).encode(),
			headers={"Authorization": f"Bearer {token}"} if token else {},
		)
		try:
			with urllib.request.urlopen(request, timeout=5) as response:
				return response.status, response.read()
		except urllib.error.HTTPError as error:
			error.close()
			return error.code, b""

	def test_a_confirmed_site_gets_a_pass_and_speaks_with_it(self):
		self.start()
		with patch.object(self.server, "site_confirms", return_value=True) as confirms:
			status, body = self.post("/pass", {"site": SITE.upper(), "code": "abc123"})
		self.assertEqual(status, 200)
		confirms.assert_called_once_with(SITE, "abc123")
		token = json.loads(body)["pass"]
		self.assertEqual(self.post("/tts", {"text": "Hello"}, token), (200, b"RIFFHello"))

	def test_no_pass_for_a_site_that_does_not_confirm_or_is_not_on_frappe_cloud(self):
		self.start()
		with patch.object(self.server, "site_confirms", return_value=False):
			self.assertEqual(self.post("/pass", {"site": SITE, "code": "abc123"})[0], 403)
		with patch.object(self.server, "site_confirms", return_value=True) as confirms:
			self.assertEqual(self.post("/pass", {"site": "voice.example.com", "code": "abc"})[0], 403)
			self.assertEqual(self.post("/pass", {"site": SITE, "code": "../x"})[0], 403)
		confirms.assert_not_called()

	def test_failed_pass_requests_stop_that_caller(self):
		self.start()
		with patch.object(self.server, "site_confirms", return_value=False) as confirms:
			statuses = {
				self.post("/pass", {"site": f"s{n}.m.frappe.cloud", "code": "abc"})[0]
				for n in range(self.server.FAILED_PASSES_PER_ADDRESS + 2)
			}
		self.assertEqual(statuses, {403, 429})
		self.assertEqual(confirms.call_count, self.server.FAILED_PASSES_PER_ADDRESS)

	def test_speech_needs_a_valid_pass(self):
		self.start()
		self.assertEqual(self.post("/tts", {"text": "Hi"})[0], 401)
		self.assertEqual(self.post("/tts", {"text": "Hi"}, "forged.pass")[0], 401)

	def test_a_blocked_site_is_refused(self):
		self.start(LMS_VOICE_BLOCKED=f" {SITE} ,x.m.frappe.cloud")
		self.assertEqual(
			self.post("/tts", {"text": "Hi"}, self.server.make_pass(SITE, 10**10 - 10**5))[0], 403
		)
		with patch.object(self.server, "site_confirms", return_value=True):
			self.assertEqual(self.post("/pass", {"site": SITE, "code": "abc"})[0], 403)

	def test_a_site_over_its_limit_waits(self):
		self.start()
		token = self.server.make_pass(SITE, time.time())
		statuses = [self.post("/tts", {"text": "Hi"}, token)[0] for _ in range(4)]
		self.assertEqual(statuses, [200, 200, 200, 429])

	def test_the_shared_secret_still_works(self):
		self.start(LMS_VOICE_TOKEN="old-secret")
		self.assertEqual(self.post("/tts", {"text": "Hi"}, "old-secret")[0], 200)
		self.assertEqual(self.post("/tts", {"text": "Hi"}, "wrong")[0], 401)

	def test_without_any_secret_it_stays_open_on_the_local_interface(self):
		self.start(LMS_VOICE_SIGNING_KEY="")
		self.assertEqual(self.post("/tts", {"text": "Hi"})[0], 200)
		self.assertEqual(self.post("/pass", {"site": SITE, "code": "abc"})[0], 404)


if __name__ == "__main__":
	unittest.main()
