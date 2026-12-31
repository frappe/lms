import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from io import BytesIO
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
			with self.subTest(ip=ip), resolves_to(ip), patch.object(HTTPAdapter, "send") as send:
				with self.assertRaises(frappe.ValidationError):
					public_web.get_final_address("https://example.com/")
				send.assert_not_called()

	def test_only_web_addresses_are_accepted(self):
		for address in ("ftp://example.com/x", "https:example.com", "https://example..com"):
			with self.subTest(address=address), self.assertRaises(frappe.ValidationError):
				public_web.get_final_address(address)

	def test_a_redirect_is_followed_to_public_addresses_alone(self):
		def lookup(host, *args, **kwargs):
			ip = "10.0.0.5" if host == "inside.example.com" else "93.184.216.34"
			return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

		def send(request, **kwargs):
			response = requests.Response()
			response.request, response.url, response.raw = request, request.url, BytesIO()
			response.status_code = 302 if request.url in leads_to else 200
			response.headers["Location"] = leads_to.get(request.url, "")
			return response

		old, new = "https://example.com/old", "https://docs.example.com/new"
		with (
			patch("socket.getaddrinfo", side_effect=lookup),
			patch.object(HTTPAdapter, "send", side_effect=send),
		):
			leads_to = {old: new}
			self.assertEqual(public_web.get_final_address(old), new)
			leads_to = {old: "https://inside.example.com/"}
			with self.assertRaises(frappe.ValidationError):
				public_web.get_final_address(old)

	def test_the_proxy_reaches_public_addresses_alone(self):
		"""An open connection to the test's own listener shows which address the proxy asked for."""
		connect = socket.create_connection

		def reach_listener(*args, **kwargs):
			connection = socket.socket()
			connection.connect(listener.getsockname())
			return connection

		with socket.create_server(("127.0.0.1", 0)) as listener, public_web.public_proxy() as proxy:
			listener.settimeout(5)
			proxy_address = ("127.0.0.1", int(proxy.rpartition(":")[2]))
			for ip, status in (("10.0.0.5", b"403"), ("93.184.216.34", b"200")):
				with (
					self.subTest(ip=ip),
					connect(proxy_address, timeout=5) as client,
					resolves_to(ip),
					patch.object(
						public_web.socket, "create_connection", side_effect=reach_listener
					) as opened,
				):
					client.sendall(b"CONNECT vz-x.b-cdn.net:443 HTTP/1.1\r\nHost: x\r\n\r\n")
					self.assertEqual(client.recv(4096).split()[1], status)
					if status == b"403":
						opened.assert_not_called()
						continue
					self.assertEqual(opened.call_args.args[0], (ip, 443))
					remote = listener.accept()[0]
					with remote:
						client.sendall(b"hello")
						self.assertEqual(remote.recv(5), b"hello")
						remote.sendall(b"world")
						self.assertEqual(client.recv(5), b"world")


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
			with (
				patch.dict("os.environ", no_proxy="example.com"),
				patch.object(transcripts.subprocess, "run") as run,
			):
				os.environ.pop("http_proxy", None)
				transcripts._audio_chunks(media, Path("/nowhere"))
			if protocols != "file":
				environment = run.call_args.kwargs["env"]
				self.assertTrue(environment["http_proxy"].startswith("http://127.0.0.1:"))
				self.assertNotIn("no_proxy", environment)
			command = run.call_args.args[0]
			self.assertEqual(command[command.index("-protocol_whitelist") + 1], protocols)
			self.assertLess(command.index("-protocol_whitelist"), command.index("-i"))
