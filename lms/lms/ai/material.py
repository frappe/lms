"""A course's material: reading uploaded files into its knowledge base, and reporting how far reading got."""

import json
import os
import re
import time

import frappe
from frappe import _
from frappe.utils import cint

PAGE_TITLE = "{file} · p.{page}"
SOURCE_DOCTYPE = "Flow Knowledge Source"
READING_CACHE = "lms_course_reading"
# Free embedding plans allow about 100 chunks a minute, so a long PDF runs into the limit.
# Waiting it out is cheaper than failing the whole file.
RATE_LIMIT_WAITS = 6
RATE_LIMIT_PAUSE = 30
RATE_LIMITED = re.compile(r"429|rate.?limit|quota", re.IGNORECASE)
# Saving one page costs about two seconds, mostly the embedding round trip, so a long PDF's
# pages are shared with this many helper jobs. A file shorter than PAGES_PER_HELPER reads alone.
READING_HELPERS = 3
PAGES_PER_HELPER = 6
PAGE_QUEUE = "lms_reading_pages"
PAGES_IN_HAND = "lms_reading_in_hand"
# How long the reading job waits on helpers with no page saved before it reads what is left
# itself: longer than a helper's every rate-limit wait on one page, so one waiting is not taken
# for dead.
HELPERS_STALLED = RATE_LIMIT_WAITS * RATE_LIMIT_PAUSE + 60


def add_sources(goal: str, file_urls: list[str]) -> None:
	"""Read files in the background, one at a time, so a long PDF neither blocks the request
	nor races other files for the provider's per-minute limit."""
	files = [frappe.get_doc("File", {"file_url": file_url}) for file_url in file_urls]
	# Material holds what a course's own people may read, and learners open it through the
	# course, so it is never a public file anyone can fetch by its address.
	if any(not file.is_private for file in files):
		frappe.throw(_("Material must be a private file. Upload it again here."), title=_("Public File"))
	for file, file_url in zip(files, file_urls, strict=True):
		document = _document_for(goal, file)
		_remember_source_file(goal, document, file_url)
		set_reading(goal, document, 0, 0)
	frappe.enqueue(
		"lms.lms.ai.material.read_sources",
		queue="long",
		timeout=60 * 60,
		enqueue_after_commit=True,
		goal=goal,
		file_urls=file_urls,
	)


def knowledge_base(goal: str):
	"""The course's knowledge base, made the first time material is read into it. Run as the system."""
	from frappe.flow.knowledge.knowledge import Knowledge

	name = frappe.db.get_value("LMS Course", goal, "knowledge_base")
	if not name:
		from lms.lms.ai.connect import ensure_search

		ensure_search()  # Flow makes no knowledge base without an embedding model
	kb = Knowledge(name or _new_knowledge_base_name(goal))
	if not name:
		frappe.db.set_value("LMS Course", goal, "knowledge_base", kb.name)
	return kb


def _new_knowledge_base_name(goal: str) -> str:
	"""Course <name>, unless a knowledge base of that name is already there. A course that was
	renamed or deleted leaves its own behind, and a new course given the freed name, such as
	untitled-course-3, read into it: it showed that course's files, and removing them took them
	from the other course too."""
	from frappe.flow.knowledge.knowledge import KB_DOCTYPE

	name = f"Course {goal}"
	if frappe.db.exists(KB_DOCTYPE, name):
		name = f"{name} {frappe.generate_hash(length=6)}"
	return name


def add_url(goal: str, url: str) -> None:
	"""Read a web page in the background: one page, cited by its title, opened at its address."""
	given, url = url.strip(), _final_address(url)
	urls = source_urls(goal)
	# Try again on a page keeps its name and place; a new address gets a name of its own.
	title = next((t for t, u in urls.items() if u in (given, url)), None) or _unique_document(
		goal, _page_title(url)
	)
	urls[title] = url
	frappe.db.set_value("LMS Course", goal, "source_urls", json.dumps(urls))
	set_reading(goal, title, 0, 0)
	frappe.enqueue(
		"lms.lms.ai.material.read_url",
		queue="long",
		timeout=15 * 60,
		enqueue_after_commit=True,
		goal=goal,
		url=url,
		title=title,
	)


def read_url(goal: str, url: str, title: str) -> None:
	"""Worker: fetch the page and index it. Flow keeps a failed page with its reason."""
	# A job: nobody to put back. Flow's knowledge records are written as the system.
	# nosemgrep: frappe-setuser - background job for a builder Learning already checked
	frappe.set_user("Administrator")

	try:
		kb = knowledge_base(goal)
		_drop_title(kb.name, title)
		kb.add_url(url, title=title)
	except Exception:
		frappe.log_error(title="Web page could not be read as material")
	finally:
		clear_reading(goal, [title])
		_report_read(goal, {title: "web_page"})
		name_once_read(goal)
		frappe.publish_realtime(
			"lms_course_material",
			{"course": goal},
			user=frappe.db.get_value("LMS Course", goal, "owner"),
			after_commit=True,
		)


def source_urls(goal: str) -> dict[str, str]:
	return json.loads(frappe.db.get_value("LMS Course", goal, "source_urls") or "{}")


def _public_url(url: str) -> str:
	"""An http(s) address on the public internet; Flow refuses anything else when it reads it, and
	refusing here keeps the title fetch to the same rule."""
	from frappe.utils import validate_url

	url = (url or "").strip()
	if not validate_url(url, valid_schemes=("http", "https")):
		frappe.throw(_("Enter a full web address, starting with https://."))
	try:
		from frappe.flow.knowledge.extract import _validate_public_url

		_validate_public_url(url)
	except ImportError:
		pass
	return url


def _final_address(url: str) -> str:
	"""Where the address really leads: Flow refuses a page that redirects, so follow the redirects
	here, checking each step is still a public address, and keep the last one."""
	import requests

	url = _public_url(url)
	for _hop in range(5):
		try:
			response = requests.head(
				url, timeout=15, allow_redirects=False, headers={"User-Agent": "Flow-Knowledge/1.0"}
			)
		except requests.RequestException:
			return url
		if not response.is_redirect or not response.headers.get("Location"):
			return url
		url = _public_url(requests.compat.urljoin(url, response.headers["Location"]))
	return url


def _page_title(url: str) -> str:
	"""The page's own title, else its last path part and host: "Sales Invoice · docs.frappe.io"."""
	from urllib.parse import urlparse

	import requests

	parts = urlparse(url)
	slug = [part for part in parts.path.split("/") if part]
	words = re.sub(r"[-_]+", " ", slug[-1]).strip().title() if slug else ""
	fallback = f"{words} · {parts.hostname}" if words else (parts.hostname or url)
	try:
		response = requests.get(
			url, timeout=15, stream=True, allow_redirects=False, headers={"User-Agent": "Flow-Knowledge/1.0"}
		)
		if not response.ok or "html" not in response.headers.get("Content-Type", "").lower():
			return fallback[:140]
		head = response.raw.read(256 * 1024, decode_content=True).decode("utf-8", errors="ignore")
	except Exception:
		return fallback[:140]
	match = re.search(r"<title[^>]*>(.*?)</title>", head, re.IGNORECASE | re.DOTALL)
	title = re.sub(r"\s+", " ", frappe.utils.strip_html_tags(match.group(1))).strip() if match else ""
	return (title or fallback)[:140]


def _unique_document(goal: str, title: str) -> str:
	"""Citations find a document by its title, so two sources never share one."""
	taken = set(documents(frappe.get_doc("LMS Course", goal)))
	candidate, n = title, 2
	while candidate in taken:
		candidate, n = f"{title} ({n})", n + 1
	return candidate


def read_sources(goal: str, file_urls: list[str]) -> None:
	"""Worker: index each file, a PDF one page per source so answers can cite the page."""
	# A job: nobody to put back. Flow's knowledge records are written as the system.
	# nosemgrep: frappe-setuser - background job for a builder Learning already checked
	frappe.set_user("Administrator")

	files = []
	try:
		kb = knowledge_base(goal)
		files = [frappe.get_doc("File", {"file_url": file_url}) for file_url in file_urls]
		for file in files:
			Reader(goal, kb, file).read()
	finally:
		# Clear every file the job was given, even one that failed to load before reading.
		clear_reading(goal, [_document_for(goal, file) for file in files] or list(reading_progress(goal)))
		_report_read(goal, {_document_for(goal, file): _file_kind(file) for file in files})
		name_once_read(goal)
		frappe.publish_realtime(
			"lms_course_material",
			{"course": goal},
			user=frappe.db.get_value("LMS Course", goal, "owner"),
			after_commit=True,
		)


def _file_kind(file) -> str:
	return "pdf" if (file.file_name or "").lower().endswith(".pdf") else "file"


def _report_read(goal: str, documents: dict[str, str]) -> None:
	"""For product events: each document read in full, or stopped on an error, and its pages."""
	from lms.lms import telemetry

	if not telemetry.tracking():
		return
	# Runs where reading ends: a failure here must not stop the page from hearing it ended.
	try:
		for entry in course_sources(goal):
			if entry["title"] in documents:
				telemetry.ai_material_read(
					documents[entry["title"]], read=entry["status"] == "Completed", pages=entry["pages"]
				)
	except Exception:
		frappe.log_error(title="Material read event could not be sent")


def name_once_read(goal: str) -> None:
	"""Reading ended: a course whose plan landed meanwhile takes its title's name now."""
	if not is_reading(goal):
		from lms.lms.ai import course_plan

		course_plan.name_once_read(goal)


class Reader:
	def __init__(self, goal: str, kb, file) -> None:
		self.goal = goal
		self.kb = kb
		self.file = file
		self.document = _document_for(goal, file)

	def read(self) -> None:
		parts = self.parts()
		done = set(
			frappe.get_all(
				SOURCE_DOCTYPE,
				filters={"knowledge_base": self.kb.name, "status": "Completed"},
				pluck="title",
			)
		)
		pending = [(title, text) for title, text in parts if title not in done]
		if len(pending) >= PAGES_PER_HELPER and all(text for _title, text in pending):
			self.read_shared(pending, len(parts))
			return
		for index, (title, text) in enumerate(parts, 1):
			set_reading(self.goal, self.document, index, len(parts))
			if title in done:
				continue
			if not self.add(title, text):
				return

	def read_shared(self, pending: list[tuple[str, str]], total: int) -> None:
		"""Read a long PDF's pages with helper jobs: all take pages from one list until it is
		empty. With no worker free, this job reads them all itself, one after another."""
		queue = _page_queue(self.goal, self.document)
		frappe.cache.delete_value([queue, _reading_stopped(self.goal, self.document)])
		for page in pending:
			frappe.cache.rpush(queue, json.dumps(page))
		frappe.cache.expire_key(queue, 2 * 60 * 60)
		helpers = min(READING_HELPERS, len(pending) // PAGES_PER_HELPER)
		for _helper in range(helpers):
			# After commit: the knowledge base may be new in this job, and a helper must find it.
			# The first page saved commits it.
			frappe.enqueue(
				"lms.lms.ai.material.read_shared_pages",
				queue="long",
				timeout=60 * 60,
				enqueue_after_commit=True,
				goal=self.goal,
				document=self.document,
				total=total,
			)
		read_pages_from(self.goal, self.document, self.kb, total)
		_wait_for_pages_in_hand(self.goal, self.document, self.kb.name)
		stopped = _reading_stopped(self.goal, self.document)
		if frappe.cache.get_value(stopped, use_local_cache=False):
			frappe.cache.delete_value(stopped)
			return
		self.read_missing(pending, total)

	def read_missing(self, pending: list[tuple[str, str]], total: int) -> None:
		"""Pages a helper took but never saved, say because its job died, read here instead."""
		_see_helpers_saves()
		saved = set(
			frappe.get_all(
				SOURCE_DOCTYPE,
				filters={"knowledge_base": self.kb.name, "status": "Completed"},
				pluck="title",
			)
		)
		for title, text in pending:
			if title in saved:
				continue
			if not index_part(self.kb, title, text=text):
				return
			set_reading(self.goal, self.document, _pages_read(self.kb.name, self.document), total)

	def parts(self) -> list[tuple[str, str | None]]:
		if not self.file.file_name.lower().endswith(".pdf"):
			return [(self.document, None)]
		return [
			(PAGE_TITLE.format(file=self.document, page=number), text)
			for number, text in _pdf_pages(self.file.get_content())
		]

	def add(self, title: str, text: str | None) -> bool:
		return index_part(self.kb, title, text=text, file_url=None if text else self.file.file_url)


def read_shared_pages(goal: str, document: str, total: int) -> None:
	"""Helper job: save pages of a long PDF that the reading job shared, until none are left."""
	# A job: nobody to put back. Flow's knowledge records are written as the system.
	# nosemgrep: frappe-setuser - background job for a builder Learning already checked
	frappe.set_user("Administrator")
	# A helper that starts after the reading ended has nothing to save. It returns before it looks
	# up the knowledge base: the course may have been renamed since, and the lookup by the old
	# name would make a new, empty one.
	# nosemgrep: frappe-cache-breaks-multitenancy - the cache's list calls add the site to the name
	if not frappe.cache.llen(_page_queue(goal, document)):
		return
	read_pages_from(goal, document, knowledge_base(goal), total)


def read_pages_from(goal: str, document: str, kb, total: int) -> None:
	"""Take pages off the shared list and save each, until it is empty. A page the provider keeps
	refusing empties the list, so every reader stops, as a single reader did."""
	queue, in_hand = _page_queue(goal, document), _pages_in_hand(goal, document)
	while True:
		# Counted before the page leaves the list, so the list and the count are never both empty
		# while a page is being saved.
		# nosemgrep: frappe-cache-breaks-multitenancy - _pages_in_hand is made with make_key
		frappe.cache.incr(in_hand)
		# nosemgrep: frappe-cache-breaks-multitenancy - _pages_in_hand is made with make_key
		frappe.cache.expire(in_hand, 2 * 60 * 60)
		page = frappe.cache.lpop(queue)
		if not page:
			# nosemgrep: frappe-cache-breaks-multitenancy - _pages_in_hand is made with make_key
			frappe.cache.decr(in_hand)
			return
		title, text = json.loads(page)
		try:
			saved = index_part(kb, title, text=text)
			# Before the page is let go: once none is in hand the reading job clears the panel.
			set_reading(goal, document, _pages_read(kb.name, document), total)
		finally:
			# nosemgrep: frappe-cache-breaks-multitenancy - _pages_in_hand is made with make_key
			frappe.cache.decr(in_hand)
		if not saved:
			frappe.cache.set_value(_reading_stopped(goal, document), 1, expires_in_sec=2 * 60 * 60)
			frappe.cache.delete_value(queue)
			return


def _wait_for_pages_in_hand(goal: str, document: str, kb: str) -> None:
	"""Reading ends once helpers have saved the pages they took, so the panel never says a file is
	read while pages of it are still being saved. A helper that saves nothing for a while is taken
	for dead, and the pages it held are read again."""
	in_hand = _pages_in_hand(goal, document)
	read, last_saved = _pages_read(kb, document), time.monotonic()
	# nosemgrep: frappe-cache-breaks-multitenancy - _pages_in_hand is made with make_key
	while cint(frappe.cache.get(in_hand)) > 0 and time.monotonic() - last_saved < HELPERS_STALLED:
		time.sleep(1)
		_see_helpers_saves()
		if (now_read := _pages_read(kb, document)) != read:
			read, last_saved = now_read, time.monotonic()
	# nosemgrep: frappe-cache-breaks-multitenancy - _pages_in_hand is made with make_key
	frappe.cache.delete(in_hand)


def _see_helpers_saves() -> None:
	"""End this job's read snapshot, which would otherwise hide the pages helpers committed since.
	Nothing is left to commit: every page this job saved was committed as it was saved."""
	frappe.db.commit()  # nosemgrep: frappe-manual-commit - only ends the read snapshot; pages are committed as saved


def _page_queue(goal: str, document: str) -> str:
	"""The list's name; the cache's list calls add the site to it themselves."""
	return f"{PAGE_QUEUE}:{goal}:{document}"


def _reading_stopped(goal: str, document: str) -> str:
	"""Set when the provider keeps refusing a page, so no reader goes on with the rest."""
	return f"lms_reading_stopped:{goal}:{document}"


def _pages_in_hand(goal: str, document: str) -> str:
	return frappe.cache.make_key(f"{PAGES_IN_HAND}:{goal}:{document}")


def _pages_read(kb: str, document: str) -> int:
	prefix = PAGE_TITLE.format(file=document, page="")
	return frappe.db.count(SOURCE_DOCTYPE, {"knowledge_base": kb, "title": ("like", f"{prefix}%")})


def index_part(kb, title: str, text: str | None = None, file_url: str | None = None) -> bool:
	"""Index one part, waiting out the provider's per-minute limit. False stops the document."""
	for attempt in range(RATE_LIMIT_WAITS + 1):
		_drop_title(kb.name, title)
		try:
			if text is None:
				kb.add_file(file_url, title=title)
			else:
				kb.add_text(text, title=title)
			frappe.db.commit()  # each page shows as read while the rest continue; nosemgrep: frappe-manual-commit
			return True
		except Exception as e:
			frappe.db.commit()  # keep the failed source so the panel can say why; nosemgrep: frappe-manual-commit
			if not RATE_LIMITED.search(str(e)):
				return True  # only this part is unreadable; the rest may be fine
			if attempt < RATE_LIMIT_WAITS:
				time.sleep(RATE_LIMIT_PAUSE)
	return False


def _drop_title(kb: str, title: str) -> None:
	for name in frappe.get_all(SOURCE_DOCTYPE, filters={"knowledge_base": kb, "title": title}, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - knowledge sources belong to the course's own knowledge base, not to a user
		frappe.delete_doc(SOURCE_DOCTYPE, name, force=True, ignore_permissions=True)


def remove_source(goal: str, document: str) -> None:
	"""Forget a document: every page of it leaves the knowledge base, so the tutor stops citing it."""
	if document in reading_progress(goal):
		frappe.throw(_("This file is still being read. Remove it once reading finishes."))
	from lms.lms.ai.course_material import remove_course

	if remove_course(goal, document):
		return
	kb = frappe.db.get_value("LMS Course", goal, "knowledge_base")
	if kb:
		page_prefix = PAGE_TITLE.format(file=document, page="")
		for name, title in frappe.get_all(
			SOURCE_DOCTYPE, filters={"knowledge_base": kb}, fields=["name", "title"], as_list=True
		):
			if title == document or title.startswith(page_prefix):
				# nosemgrep: lms-unjustified-ignore-permissions - knowledge sources belong to the course's own knowledge base, not to a user
				frappe.delete_doc(SOURCE_DOCTYPE, name, force=True, ignore_permissions=True)
	files = json.loads(frappe.db.get_value("LMS Course", goal, "source_files") or "{}")
	if files.pop(document, None) is not None:
		frappe.db.set_value("LMS Course", goal, "source_files", json.dumps(files))
	urls = source_urls(goal)
	if urls.pop(document, None) is not None:
		frappe.db.set_value("LMS Course", goal, "source_urls", json.dumps(urls))


def course_sources(goal: str) -> list[dict]:
	"""One entry per uploaded document, with its pages, status and reading progress."""
	from lms.lms.ai.setup import friendly_error

	# The knowledge base is made by the first read, so material still waiting for it is listed too.
	kb = frappe.db.get_value("LMS Course", goal, "knowledge_base")
	rows = (
		frappe.get_all(
			SOURCE_DOCTYPE,
			filters={"knowledge_base": kb},
			fields=["title", "status", "chunk_count", "error_log"],
			order_by="creation asc",
		)
		if kb
		else []
	)
	from lms.lms.ai.course_material import course_documents

	courses = course_documents(goal)
	documents: dict[str, dict] = {}
	for document, course in courses.items():
		_entry(documents, document).update(empty=True, **course)
	for document, url in source_urls(goal).items():
		_entry(documents, document).update(url=url)
	for row in rows:
		entry = _entry(documents, _document_of(row.title, courses))
		entry.pop("empty", None)
		entry["pages"] += 1
		entry["chunks"] += cint(row.chunk_count)
		if row.status != "Completed":
			entry["status"] = row.status
			entry["error"] = friendly_error(row.error_log)
	for document, progress in reading_progress(goal).items():
		entry = _entry(documents, document)
		entry.update(status="Reading", error=None, page=progress["page"], total=progress["total"])
	return list(documents.values())


def _document_of(title: str, courses: dict[str, str]) -> str:
	"""The document a knowledge base entry belongs to: a course for a lesson, a file for a page."""
	course = next((document for document in courses if title.startswith(f"{document} · ")), None)
	return course or title.split(" · p.")[0]


def is_reading(goal: str) -> bool:
	return bool(reading_progress(goal))


def reading_progress(goal: str) -> dict[str, dict]:
	return frappe.cache.get_value(f"{READING_CACHE}:{goal}") or {}


def excerpt(goal: str, document: str, page: int | None, near: str = "", length: int = 420) -> str | None:
	"""The passage of a cited page closest to the sentence that cited it."""
	kb = frappe.db.get_value("LMS Course", goal, "knowledge_base")
	title = PAGE_TITLE.format(file=document, page=page) if page else document
	source = frappe.db.get_value(SOURCE_DOCTYPE, {"knowledge_base": kb, "title": title})
	if not source:
		return None
	chunks = frappe.get_all(
		"Flow Knowledge Chunk", filters={"source": source}, pluck="content", order_by="chunk_index asc"
	)
	if not chunks:
		return None
	words = set(re.findall(r"\w{4,}", near.lower()))
	best = max(chunks, key=lambda chunk: len(words & set(re.findall(r"\w{4,}", chunk.lower()))))
	sentences = re.split(r"(?<=[.!?])\s+", " ".join(best.split()))
	start = max(
		range(len(sentences)), key=lambda i: len(words & set(re.findall(r"\w{4,}", sentences[i].lower())))
	)
	text = " ".join(sentences[start:])
	return text if len(text) <= length else text[:length].rsplit(" ", 1)[0] + "…"


def source_url(goal: str, document: str) -> str | None:
	"""The web page a citation's document title came from."""
	return source_urls(goal).get(document)


def source_file_url(goal: str, document: str) -> str | None:
	"""The uploaded file a citation's document title came from."""
	return json.loads(frappe.db.get_value("LMS Course", goal, "source_files") or "{}").get(document)


def _entry(documents: dict[str, dict], document: str) -> dict:
	return documents.setdefault(
		document, {"title": document, "pages": 0, "chunks": 0, "status": "Completed", "error": None}
	)


def set_reading(goal: str, document: str, page: int, total: int) -> None:
	progress = reading_progress(goal)
	progress[document] = {"page": page, "total": total}
	frappe.cache.set_value(f"{READING_CACHE}:{goal}", progress, expires_in_sec=2 * 60 * 60)


def clear_reading(goal: str, documents: list[str]) -> None:
	progress = {
		document: step for document, step in reading_progress(goal).items() if document not in documents
	}
	if progress:
		frappe.cache.set_value(f"{READING_CACHE}:{goal}", progress, expires_in_sec=2 * 60 * 60)
	else:
		frappe.cache.delete_value(f"{READING_CACHE}:{goal}")


def _remember_source_file(goal: str, title: str, file_url: str) -> None:
	files = json.loads(frappe.db.get_value("LMS Course", goal, "source_files") or "{}")
	files[title] = file_url
	frappe.db.set_value("LMS Course", goal, "source_files", json.dumps(files))


def _document_name(file) -> str:
	return os.path.splitext(file.file_name)[0]


def _document_for(goal: str, file) -> str:
	"""The name a file is cited by. Read again, it keeps its name; another file never takes it,
	not Policy.txt after Policy.pdf, nor a new upload of the same name, or the old text would
	stay indexed under the new file."""
	files = json.loads(frappe.db.get_value("LMS Course", goal, "source_files") or "{}")
	kept = next((title for title, url in files.items() if url == file.file_url), None)
	return kept or _unique_document(goal, _document_name(file))


def _pdf_pages(content: bytes) -> list[tuple[int, str]]:
	import io

	import pdfplumber

	with pdfplumber.open(io.BytesIO(content)) as pdf:
		pages = [(number, (page.extract_text() or "").strip()) for number, page in enumerate(pdf.pages, 1)]
	return [(number, text) for number, text in pages if text]


def has_material(course: str) -> bool:
	knowledge_base = frappe.db.get_value("LMS Course", course, "knowledge_base")
	return bool(
		knowledge_base
		and frappe.db.exists(SOURCE_DOCTYPE, {"knowledge_base": knowledge_base, "status": "Completed"})
	)


def documents(course) -> list[str]:
	"""The names citations can point at: uploaded files, web pages, then linked courses."""
	return (
		list(json.loads(course.source_files or "{}"))
		+ list(json.loads(course.source_urls or "{}"))
		+ [row.document for row in course.source_courses]
	)
