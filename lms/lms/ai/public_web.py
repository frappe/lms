import ipaddress
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

import frappe
import requests
from frappe import _
from frappe.utils import validate_url
from requests.adapters import HTTPAdapter

USER_AGENT = "Flow-Knowledge/1.0"


class PinnedAdapter(HTTPAdapter):
	"""Connects to `ip`, the address checked public, whatever the host resolves to by the time
	the request goes out (DNS rebinding). TLS still checks the certificate against the host."""

	def __init__(self, ip: str) -> None:
		self.ip = ip
		super().__init__()

	def send(
		self,
		request: requests.PreparedRequest,
		stream: bool = False,
		timeout: Any = None,
		verify: bool | str = True,
		cert: Any = None,
		proxies: Any = None,
	) -> requests.Response:
		parts = urlparse(str(request.url))
		host = f"[{self.ip}]" if ":" in self.ip else self.ip
		request.headers["Host"] = parts.netloc
		request.url = parts._replace(netloc=f"{host}:{parts.port}" if parts.port else host).geturl()
		if parts.scheme == "https":
			self.poolmanager.connection_pool_kw.update(
				server_hostname=parts.hostname, assert_hostname=parts.hostname
			)
		return super().send(request, stream, timeout, verify, cert, proxies)


def get_public_ip(url: str) -> str:
	"""The address `url`'s host resolves to, when every address it has is on the public internet."""
	if not validate_url(url, valid_schemes=("http", "https")):
		frappe.throw(_("Enter a full web address, starting with https://."))
	host = urlparse(url).hostname
	try:
		infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
	except (socket.gaierror, UnicodeError):
		frappe.throw(_("Could not find the site {0}.").format(host))
	ips = [ipaddress.ip_address(info[4][0]) for info in infos]
	if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
		frappe.throw(_("Enter the address of a public web page."))
	return str(ips[0])


def fetch(method: str, url: str, **kwargs: Any) -> requests.Response:
	"""One request, no redirects followed, to the public address `url`'s host was checked at."""
	session = requests.Session()
	adapter = PinnedAdapter(get_public_ip(url))
	session.mount("http://", adapter)
	session.mount("https://", adapter)
	return session.request(
		method, url, allow_redirects=False, headers={"User-Agent": USER_AGENT}, **{"timeout": 15, **kwargs}
	)


def get_final_address(url: str) -> str:
	"""Where the address really leads: Flow refuses a page that redirects, so follow the redirects
	here, checking each step is still a public address, and keep the last one."""
	url = (url or "").strip()
	get_public_ip(url)
	for _hop in range(5):
		try:
			response = fetch("HEAD", url)
		except requests.RequestException:
			return url
		if not response.is_redirect or not response.headers.get("Location"):
			return url
		url = urljoin(url, response.headers["Location"])
		get_public_ip(url)
	return url
