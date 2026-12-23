# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = [
#     "kokoro>=0.9",
#     "soundfile",
#     "faster-whisper>=1.2.1",
#     "av>=15.1,<17",
#     "en-core-web-sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl",
# ]
#
# [tool.uv.sources]
# torch = { index = "pytorch-cpu", marker = "sys_platform == 'linux'" }
#
# [[tool.uv.index]]
# name = "pytorch-cpu"
# url = "https://download.pytorch.org/whl/cpu"
# explicit = true
# ///
# av: 14's Linux wheels left PyPI, and faster-whisper 1.2.1 works with 15 and 16, which have them.
# en-core-web-sm: Kokoro's text front end needs spaCy's small English model. Left to itself,
# spaCy downloads it on first use with pip or uv, which a service under systemd has neither of.
# On Linux, torch comes from PyTorch's CPU index: the default build drags in 3 GB of CUDA
# libraries that a server without a GPU never uses.
"""Learning's voice server: Kokoro-82M speaks, Whisper listens. No API costs, no GPU.

Run it with uv, which keeps its dependencies out of the bench env:

    uv run apps/lms/scripts/kokoro_server.py

The first start downloads the models from Hugging Face (~550MB). Then point the site at
it in site_config.json: "lms_local_tts_url": "http://127.0.0.1:8765".

On a server of its own (see scripts/voice-server/README.md) set these in the environment:

    LMS_VOICE_SIGNING_KEY  secret that signs each site's pass (lms/lms/ai/voice.py explains passes)
    LMS_VOICE_TOKEN        optional shared secret, for sites that still send one instead of a pass
    LMS_VOICE_LIMIT        voice calls a site may make in an hour, 3000 by default
    LMS_VOICE_SITE_LIMITS  higher limits for named sites, e.g. "launchpad.bom.frappe.cloud=10000"
    LMS_VOICE_BLOCKED      site names refused, comma separated
    LMS_VOICE_USAGE_LOG    file that gets each site's calls per hour, ~/voice-usage.jsonl by default
    LMS_VOICE_HOST         address to listen on, 127.0.0.1 by default (put Caddy in front)
    LMS_VOICE_PORT         8765 by default
    LMS_VOICE_MAX_MB       largest upload accepted, 25 by default (a 10 minute video piece is ~2.5)
    LMS_VOICE_WHISPER      Whisper model, small.en by default; medium.en hears better, slower
    LMS_VOICE_KEEP_LAST    1 keeps the last recording at /tmp/lms_last_turn.webm, for debugging

POST /pass with {"site": ..., "code": ...} answers {"pass": ..., "expires_in": seconds}, once
     the site confirms the code at https://<site>/api/method/lms.lms.ai.voice.confirm_code.
POST /tts with {"text": ..., "voice": "af_heart"} answers with a WAV.
POST /stt with recorded audio (any format ffmpeg reads, e.g. webm or mp3) answers {"text": ...}.
GET  /health answers {"ok": true, "whisper": true} once both models are loaded.
"""

import base64
import collections
import hashlib
import hmac
import io
import json
import multiprocessing
import os
import pathlib
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("LMS_VOICE_HOST", "127.0.0.1")
PORT = int(os.environ.get("LMS_VOICE_PORT", "8765"))
TOKEN = os.environ.get("LMS_VOICE_TOKEN", "")
SIGNING_KEY = os.environ.get("LMS_VOICE_SIGNING_KEY", "").encode()
LIMIT = int(os.environ.get("LMS_VOICE_LIMIT", "3000"))
# A higher hourly limit for named sites, as "site=calls" pairs, comma separated.
SITE_LIMITS = {
	site.strip().lower(): int(calls)
	for site, _, calls in (
		pair.partition("=") for pair in os.environ.get("LMS_VOICE_SITE_LIMITS", "").split(",")
	)
	if site.strip() and calls.strip().isdigit()
}
BLOCKED = {
	name.strip().lower() for name in os.environ.get("LMS_VOICE_BLOCKED", "").split(",") if name.strip()
}
USAGE_LOG = pathlib.Path(os.environ.get("LMS_VOICE_USAGE_LOG", "~/voice-usage.jsonl")).expanduser()
MAX_BYTES = int(float(os.environ.get("LMS_VOICE_MAX_MB", "25")) * 1024 * 1024)
WHISPER_MODEL = os.environ.get("LMS_VOICE_WHISPER", "small.en")
KEEP_LAST = os.environ.get("LMS_VOICE_KEEP_LAST") == "1"

# Every use of the speech model runs on this one thread, from loading it to each sentence.
# Torch keeps a pool of CPU threads per calling thread: when requests arrived on new threads,
# the pools fought over the CPUs and each sentence took about twice as long. One thread also
# keeps sentence requests in order, one at a time.
speech_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="speech")
# Loaded when the server starts, not on import: Whisper's process imports this file too.
pipeline = None

# Whisper runs in a process of its own. In this one, its first transcription left every
# sentence after it about 70% slower (0.65s to 1.1s for "Right."), for as long as the server
# ran: its threading library and torch's fought over the CPUs.
whisper = None
whisper_pool: ProcessPoolExecutor | None = None
whisper_lock = threading.Lock()


# The voices Learning's characters use, kept in step with KOKORO_VOICES in lms/lms/ai/tts.py.
VOICES = os.environ.get("LMS_VOICE_PRELOAD", "af_heart,af_bella,af_sky,am_fenrir,am_michael,am_puck").split(
	","
)


def warm_voices() -> None:
	"""Load every character's voice and run one short sentence through each. Without it, the
	first line in a new voice waits seconds for the voice to load, after every restart."""
	for voice in [v.strip() for v in VOICES if v.strip()]:
		try:
			synthesize("Ready.", voice)
		except Exception as error:  # a missing voice must not stop the server
			print(f"Voice {voice} not warmed: {error}", flush=True)
	print("Voices ready", flush=True)


def load_whisper() -> None:
	"""Starts the transcriber's process and loads (first time, downloads) its model, so the first
	turn is not minutes."""
	global whisper_pool
	with whisper_lock:
		if whisper_pool is None:
			pool = ProcessPoolExecutor(
				max_workers=1,
				mp_context=multiprocessing.get_context("spawn"),
				initializer=_whisper_start,
			)
			pool.submit(_whisper_ready).result()
			whisper_pool = pool
			print("Whisper ready", flush=True)


def _whisper_start() -> None:
	"""In Whisper's own process: load the model once."""
	global whisper
	from faster_whisper import WhisperModel

	# "small" holds up on accented English; int8 keeps CPU latency near realtime.
	# English only: the same speed as "small", and fewer misheard words for English speakers.
	whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")


def _whisper_ready() -> bool:
	return whisper is not None


def synthesize(text: str, voice: str, speed: float = 1.0) -> bytes:
	import numpy
	import soundfile

	segments = speech_thread.submit(
		lambda: [audio for _, _, audio in pipeline(text, voice=voice, speed=speed)]
	).result()
	audio = numpy.concatenate(segments)
	# Players fade in and eat the first instants, which makes the opening word sound
	# quiet; a breath of lead-in protects it. Peak normalization keeps every sentence
	# at the same loudness.
	peak = float(numpy.max(numpy.abs(audio))) if audio.size else 0.0
	if peak > 0:
		audio = audio * (0.9 / peak)
	audio = numpy.concatenate([numpy.zeros(int(0.08 * 24000), dtype=audio.dtype), audio])
	buffer = io.BytesIO()
	soundfile.write(buffer, audio, 24000, format="WAV")
	return buffer.getvalue()


def transcribe(data: bytes, hint: str = "") -> str:
	if KEEP_LAST:
		# The last turn stays on disk, so "it heard nothing" can be answered by listening.
		pathlib.Path("/tmp/lms_last_turn.webm").write_bytes(data)
	load_whisper()
	return whisper_pool.submit(_whisper_transcribe, data, hint).result()


def _whisper_transcribe(data: bytes, hint: str) -> str:
	"""In Whisper's own process: one recorded turn as text."""
	segments, _info = whisper.transcribe(
		io.BytesIO(data),
		language="en",
		vad_filter=True,
		# The session's own words (assembly point, fire warden, the character's name), so
		# Whisper expects them instead of hearing "possibly point".
		initial_prompt=hint or None,
		# Greedy decoding: a turn is seconds long, and beam search triples the wait.
		beam_size=1,
		condition_on_previous_text=False,
	)
	return " ".join(segment.text.strip() for segment in segments).strip()


# Passes: which site is calling. Learning's side is lms/lms/ai/voice.py.

# The names only Frappe Cloud serves, kept in step with SITE_ENDINGS in lms/lms/ai/voice.py.
SITE_ENDINGS = (".frappe.cloud", ".erpnext.com", ".frappehr.com")
SITE_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
PASS_SECONDS = 24 * 60 * 60
# Each pass request makes this server call a site, so they are few. A site needs one a day, but
# its workers may all ask at once when the pass runs out or this server restarts with a new key.
PASSES_PER_SITE = 60
# A pass request is a site name and a code.
PASS_BYTES = 1024
# The longest a request may take to send its body, and to finish sending one we refused.
BODY_SECONDS = 120
DRAIN_SECONDS = 10
# Pass requests that no site confirmed, from one address: a caller trying names or codes.
FAILED_PASSES_PER_ADDRESS = 30
# Requests for a site that holds no valid pass yet, each one a call to that site. Fewer than the
# site's own limit on confirm_code, so others cannot make the site turn the voice machine away.
FIRST_PASS_CHECKS_PER_SITE = 50
# Renewals a site may ask for in an hour, confirmed or not. Only a holder of its pass uses these.
RENEWALS_PER_SITE = 30


def make_pass(site: str, now: float) -> str:
	claims = base64.urlsafe_b64encode(json.dumps({"site": site, "exp": int(now) + PASS_SECONDS}).encode())
	return f"{claims.decode()}.{_signature(claims)}"


def read_pass(token: str, now: float) -> str | None:
	"""The site a pass was made for, or None when it is forged or expired."""
	claims, _, signature = token.partition(".")
	if not SIGNING_KEY or not hmac.compare_digest(signature.encode(), _signature(claims.encode()).encode()):
		return None
	try:
		data = json.loads(base64.urlsafe_b64decode(claims))
	except ValueError:
		return None
	return data["site"] if data.get("exp", 0) > now else None


def _signature(claims: bytes) -> str:
	return hmac.new(SIGNING_KEY, claims, hashlib.sha256).hexdigest()


def is_cloud_site(site: str) -> bool:
	return bool(SITE_NAME.match(site)) and site.endswith(SITE_ENDINGS)


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
	"""A Frappe Cloud name may redirect to the site's own domain: follow that, over HTTPS only."""

	max_redirections = 3

	def redirect_request(self, req, fp, code, msg, headers, newurl):
		if not newurl.startswith("https://"):
			raise urllib.error.HTTPError(newurl, code, "Redirect off HTTPS", headers, fp)
		return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_HttpsOnly)


def site_confirms(site: str, code: str) -> bool:
	"""Ask the site, at the name only Frappe Cloud serves, whether it sent this code."""
	query = urllib.parse.urlencode({"code": code})
	url = f"https://{site}/api/method/lms.lms.ai.voice.confirm_code?{query}"
	try:
		with _opener.open(url, timeout=5) as response:
			answer = json.loads(response.read(1000))
	except (OSError, ValueError):
		return False
	return isinstance(answer, dict) and answer.get("message") is True


class Usage:
	"""Calls per site in the current hour. Each finished hour goes to USAGE_LOG as counts only."""

	def __init__(self, log: pathlib.Path):
		self.log = log
		self.lock = threading.Lock()
		self.hour = ""
		self.calls: collections.Counter = collections.Counter()
		self.passes: collections.Counter = collections.Counter()
		self.failed: collections.Counter = collections.Counter()
		self.checks: collections.Counter = collections.Counter()
		self.renewals: collections.Counter = collections.Counter()

	def allow_call(self, site: str, now: float) -> bool:
		with self.lock:
			self._roll(now)
			# The shared secret and the local interface are the operator's own: counted, not limited.
			if site not in ("token", "local") and self.calls[site] >= SITE_LIMITS.get(site, LIMIT):
				return False
			self.calls[site] += 1
			return True

	def allow_pass(self, site: str, address: str, renewal: bool, now: float) -> bool:
		"""Take a place before asking the site. A request counts as failed for its address until the
		site confirms it, so requests sent together cannot pass the limit. A renewal, sent with the
		site's own valid pass, skips the address and first pass limits: others cannot block it."""
		with self.lock:
			self._roll(now)
			if self.passes[site] >= PASSES_PER_SITE:
				return False
			if renewal:
				if self.renewals[site] >= RENEWALS_PER_SITE:
					return False
				self.renewals[site] += 1
			else:
				if self.failed[address] >= FAILED_PASSES_PER_ADDRESS:
					return False
				if self.checks[site] >= FIRST_PASS_CHECKS_PER_SITE:
					return False
				self.failed[address] += 1
				self.checks[site] += 1
			return True

	def pass_given(self, site: str, address: str, renewal: bool, now: float) -> None:
		with self.lock:
			self._roll(now)
			self.passes[site] += 1
			if not renewal:
				self.failed[address] = max(self.failed[address] - 1, 0)

	def _roll(self, now: float) -> None:
		hour = time.strftime("%Y-%m-%dT%H:00Z", time.gmtime(now))
		if hour == self.hour:
			return
		self._write()
		self.hour = hour
		self.calls.clear()
		self.passes.clear()
		self.failed.clear()
		self.checks.clear()
		self.renewals.clear()

	def flush(self) -> None:
		"""Write this hour's counts so far, on shutdown. A restart in the same hour adds a second line."""
		with self.lock:
			self._write()
			self.calls.clear()

	def _write(self) -> None:
		if not self.calls:
			return
		try:
			with self.log.open("a") as log:
				for site, calls in sorted(self.calls.items()):
					log.write(json.dumps({"hour": self.hour, "site": site, "calls": calls}) + "\n")
		except OSError as error:
			print(f"Usage not written: {error}", flush=True)


usage = Usage(USAGE_LOG)


class Handler(BaseHTTPRequestHandler):
	# Seconds one read or write may wait. read_body also limits the whole body.
	timeout = 30

	def do_GET(self):
		if self.path != "/health":
			self.send_error(404)
			return
		self.answer(
			json.dumps({"ok": True, "whisper": whisper_pool is not None}).encode(), "application/json"
		)

	def do_POST(self):
		try:
			if self.path == "/pass":
				body = self.read_body(PASS_BYTES)
				if body is not None:
					self.give_pass(body)
				return
			if self.path not in ("/tts", "/stt"):
				self.send_error(404)
				return
			# Before the body, so a caller without a pass cannot hold a thread with a slow upload.
			site = self.caller()
			if site is None:
				self.refuse(401, "Missing, wrong or expired pass")
			elif site in BLOCKED:
				self.refuse(403, "This site may not use voice")
			elif not usage.allow_call(site, time.time()):
				self.refuse(429, "Over this site's voice calls for the hour")
			elif (body := self.read_body(MAX_BYTES)) is None:
				return
			elif self.path == "/tts":
				payload = json.loads(body)
				self.answer(
					synthesize(
						payload["text"][:1000],
						payload.get("voice") or "af_heart",
						min(max(float(payload.get("speed") or 1.0), 0.7), 1.4),
					),
					"audio/wav",
				)
			elif self.path == "/stt":
				hint = urllib.parse.unquote(self.headers.get("X-Hint") or "")[:600]
				text = transcribe(body, hint)
				self.answer(json.dumps({"text": text}).encode(), "application/json")
		except Exception as error:  # noqa: BLE001 - one bad request must not kill the server
			self.send_error(500, str(error)[:200])

	def read_body(self, limit: int) -> bytes | None:
		length = int(self.headers.get("Content-Length") or 0)
		if length <= 0:
			self.send_error(400, "Empty request")
			return None
		if length > limit:
			self.send_error(413, f"Larger than {limit} bytes")
			return None
		body = self._read(length, BODY_SECONDS)
		if body is None:
			self.send_error(408, "The request took too long to send")
		return body

	def refuse(self, code: int, message: str) -> None:
		"""Answer, then read what the caller is still sending, for a moment. Closing on unread data
		resets the connection, and the caller would see that, not this answer."""
		self.send_error(code, message)
		self._read(min(int(self.headers.get("Content-Length") or 0), MAX_BYTES), DRAIN_SECONDS, keep=False)

	def _read(self, length: int, seconds: float, keep: bool = True) -> bytes | None:
		"""`length` bytes, or None once `seconds` have passed in all."""
		deadline, parts = time.monotonic() + seconds, []
		while length > 0:
			if time.monotonic() > deadline:
				return None
			try:
				part = self.rfile.read1(min(length, 64 * 1024))
			except OSError:
				return None
			if not part:
				return None
			length -= len(part)
			if keep:
				parts.append(part)
		return b"".join(parts)

	def give_pass(self, body: bytes) -> None:
		if not SIGNING_KEY:
			self.send_error(404)
			return
		payload = json.loads(body)
		site, code = str(payload.get("site") or "").lower(), str(payload.get("code") or "")
		address = self.client_address_behind_proxy()
		renewal = self.caller() == site
		if not is_cloud_site(site) or site in BLOCKED or not code.isalnum():
			self.send_error(403, "Only Frappe Cloud sites get a pass")
		elif not usage.allow_pass(site, address, renewal, time.time()):
			self.send_error(429, "Too many pass requests this hour")
		elif not site_confirms(site, code):
			self.send_error(403, "The site did not confirm the code")
		else:
			usage.pass_given(site, address, renewal, time.time())
			answer = {"pass": make_pass(site, time.time()), "expires_in": PASS_SECONDS}
			self.answer(json.dumps(answer).encode(), "application/json")

	def client_address_behind_proxy(self) -> str:
		"""The caller's address. Behind Caddy or nginx on this machine, the one the proxy added last."""
		peer = self.client_address[0]
		forwarded = self.headers.get("X-Forwarded-For")
		if peer == "127.0.0.1" and forwarded:
			return forwarded.split(",")[-1].strip()
		return peer

	def caller(self) -> str | None:
		"""Who is calling: a site's name from its pass, "token" for the shared secret, or None.
		With neither a signing key nor a token, anyone on the local interface may call."""
		if not (SIGNING_KEY or TOKEN):
			return "local"
		sent = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
		# Bytes: a header with characters outside ASCII would make compare_digest raise.
		if TOKEN and hmac.compare_digest(sent.encode(), TOKEN.encode()):
			return "token"
		return read_pass(sent, time.time())

	def answer(self, payload: bytes, content_type: str) -> None:
		self.send_response(200)
		self.send_header("Content-Type", content_type)
		self.send_header("Content-Length", str(len(payload)))
		self.end_headers()
		self.wfile.write(payload)

	def log_message(self, format, *args):  # noqa: A002 - BaseHTTPRequestHandler's signature
		pass  # one line per sentence is just noise


if __name__ == "__main__":
	if HOST != "127.0.0.1" and not (SIGNING_KEY or TOKEN):
		raise SystemExit("Set LMS_VOICE_SIGNING_KEY before listening on anything but 127.0.0.1.")
	from kokoro import KPipeline

	# American English; British voices still work
	pipeline = speech_thread.submit(KPipeline, lang_code="a", repo_id="hexgrad/Kokoro-82M").result()
	threading.Thread(target=load_whisper, daemon=True).start()
	threading.Thread(target=warm_voices, daemon=True).start()
	print(f"Kokoro speaking on http://{HOST}:{PORT}/tts", flush=True)
	# systemd stops the service with SIGTERM: leave through `finally`, so this hour's counts are kept.
	signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
	try:
		ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
	finally:
		usage.flush()
