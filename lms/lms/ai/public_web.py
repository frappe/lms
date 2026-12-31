import re
import select
import socket
import socketserver
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlparse

import frappe
import requests
from frappe import _
from frappe.utils import validate_url
from frappe.utils.safe_exec import BlockedRequest, get_safe_request_session, validate_request_address
from requests.adapters import Retry

USER_AGENT = "Flow-Knowledge/1.0"


def resolve_public_ip(host: str) -> str:
	"""An address of `host`, when every address it has is on the public internet."""
	ips = [info[4][0] for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)]
	for ip in ips:
		validate_request_address(ip)
	return ips[0]


class PublicTunnel(socketserver.StreamRequestHandler):
	"""One HTTPS connection through `public_proxy`. Runs in a thread without a site."""

	timeout = 60

	def handle(self) -> None:
		request = re.match(rb"CONNECT \[?([^\s\]]+)\]?:(\d{1,5}) ", self.rfile.readline(4096))
		while self.rfile.readline(4096).strip():
			pass
		try:
			if not request:
				return
			ip = resolve_public_ip(request[1].decode())
			with socket.create_connection((ip, int(request[2])), timeout=self.timeout) as remote:
				self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
				self.relay(remote)
		except BlockedRequest:
			self.wfile.write(b"HTTP/1.1 403 Forbidden\r\n\r\n")
		except (OSError, OverflowError, UnicodeError):
			return

	def relay(self, remote: socket.socket) -> None:
		others = {self.connection: remote, remote: self.connection}
		while ready := select.select(list(others), [], [], self.timeout)[0]:
			for source in ready:
				data = source.recv(65536)
				if not data:
					return
				others[source].sendall(data)


@contextmanager
def public_proxy() -> Iterator[str]:
	"""The address of a proxy, open while the block runs, for a program that opens addresses by
	itself: every connection goes to the address its host was checked public at."""
	with socketserver.ThreadingTCPServer(("127.0.0.1", 0), PublicTunnel) as server:
		server.daemon_threads = True
		threading.Thread(target=server.serve_forever, daemon=True).start()
		try:
			yield f"http://127.0.0.1:{server.server_address[1]}"
		finally:
			server.shutdown()


def fetch(method: str, url: str, **kwargs: Any) -> requests.Response:
	"""One request that Frappe keeps, with each redirect it follows, to public addresses."""
	session = get_safe_request_session()
	# Frappe tries five times; someone is waiting for this answer.
	session.get_adapter(url).max_retries = Retry(total=0, read=False)
	options = {"allow_redirects": False, "timeout": 15, **kwargs}
	return session.request(method, url, headers={"User-Agent": USER_AGENT}, **options)


def get_final_address(url: str) -> str:
	"""Where the address really leads: Flow refuses a page that redirects."""
	url = (url or "").strip()
	if not validate_url(url, valid_schemes=("http", "https")) or not urlparse(url).hostname:
		frappe.throw(_("Enter a full web address, starting with https://."))
	try:
		return fetch("HEAD", url, allow_redirects=True).url
	except (BlockedRequest, UnicodeError):
		frappe.throw(_("This page could not be found, or it is not public."))
	except requests.RequestException:
		return url
