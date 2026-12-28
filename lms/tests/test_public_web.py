import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
import requests
from frappe.tests import UnitTestCase
from requests.adapters import HTTPAdapter

from lms.lms.ai import public_web, transcripts


def resolves_to(ip: str):
	return patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))])


class TestPublicWeb(UnitTestCase):
	def test_an_internal_address_is_refused(self):
		for ip in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "100.64.0.1"):
			with self.subTest(ip=ip), resolves_to(ip), self.assertRaises(frappe.ValidationError):
				public_web.get_public_ip("https://example.com/")

	def test_the_request_goes_to_the_checked_address(self):
		sent = []
		response = requests.Response()
		response.status_code = 200

		def send(request, *args):
			sent.append(request)
			return response

		with resolves_to("93.184.216.34"), patch.object(HTTPAdapter, "send", side_effect=send):
			public_web.fetch("GET", "https://example.com/page")
			# A later lookup that answers otherwise changes nothing: the address is pinned.
			with resolves_to("127.0.0.1"):
				adapter = public_web.PinnedAdapter("93.184.216.34")
				adapter.send(requests.Request("GET", "https://example.com/x").prepare())
		self.assertEqual(
			[request.url for request in sent], ["https://93.184.216.34/page", "https://93.184.216.34/x"]
		)
		self.assertEqual(sent[0].headers["Host"], "example.com")
		self.assertEqual(adapter.poolmanager.connection_pool_kw["server_hostname"], "example.com")


class TestVideoReading(UnitTestCase):
	"""A video's owner decides what its addresses answer: captions come from checked addresses, streams over https."""

	def test_captions_that_lead_inside_the_network_are_not_read(self):
		with resolves_to("10.0.0.5"), patch.object(HTTPAdapter, "send") as send:
			self.assertIsNone(transcripts._fetch_vtt("https://vz-x.b-cdn.net/v/captions/en.vtt"))
		send.assert_not_called()

	@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
	def test_an_upload_that_names_another_file_is_not_followed(self):
		with tempfile.TemporaryDirectory() as folder:
			sound = Path(folder) / "sound.mkv"
			subprocess.run(
				["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", str(sound)], check=True
			)
			upload = Path(folder) / "upload.mp4"
			upload.write_text("ffconcat version 1.0\nfile sound.mkv\n")
			self.assertTrue(transcripts._audio_chunks(str(sound), Path(folder)))
			with self.assertRaises(subprocess.CalledProcessError):
				transcripts._audio_chunks(str(upload), Path(folder))

	def test_a_stream_reaches_neither_plain_http_nor_the_servers_files(self):
		for media, protocols in (
			("https://vz-x.b-cdn.net/v/playlist.m3u8", "https,httpproxy,tls,tcp,crypto"),
			("/files/lesson.mp4", "file"),
		):
			with patch.object(transcripts.subprocess, "run") as run:
				transcripts._audio_chunks(media, Path("/nowhere"))
			command = run.call_args.args[0]
			self.assertEqual(command[command.index("-protocol_whitelist") + 1], protocols)
			self.assertLess(command.index("-protocol_whitelist"), command.index("-i"))
