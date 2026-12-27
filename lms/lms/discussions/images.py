"""Private images people attach to a discussion reply, for everyone who can read it."""

from html import escape
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.query_builder.functions import Locate
from frappe.rate_limiter import rate_limit
from werkzeug.wrappers import Response

from lms.lms.discussions.access import can_participate
from lms.lms.doctype.course_lesson import course_lesson
from lms.lms.learner_methods import allow_learners

ENDPOINT = "/api/method/lms.lms.discussions.images.serve_image?file_url="


# Same ceiling as the lesson and quiz media endpoints: one hit per image, often behind a
# shared NAT, and a 429 shows only as a broken image.
@allow_learners
@frappe.whitelist(methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60)
def serve_image(file_url: str) -> Response:
	"""Stream a private file from a discussion reply to anyone who takes part in the discussion.
	Only replies written by the uploader count, so pasting someone else's private file URL
	into a reply does not open it."""
	file_url = unquote(file_url)
	if ".." in file_url or not file_url.startswith("/private/files/"):
		frappe.throw(_("Invalid file path"))
	uploads = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_private": 1},
		fields=["owner", "file_name", "file_url"],
		order_by="creation asc, name asc",
	)
	# The filter matches case-insensitively; the bytes on disk belong to one exact path.
	uploads = [row for row in uploads if row.file_url == file_url]
	# Frappe stores identical files once, so people who upload the same image share its URL.
	if not uploads or not any(
		can_participate(topic.reference_doctype, topic.reference_docname)
		for topic in get_topics_citing_upload(file_url, {upload.owner for upload in uploads})
	):
		frappe.logger("lms.security").warning(
			"Discussion image denied: user=%s file_url=%s", frappe.session.user, file_url
		)
		raise frappe.PermissionError

	relative_path = file_url.removeprefix("/private")
	download_name = course_lesson._download_name(uploads[0].file_name, relative_path)
	return course_lesson._serve_private_file(relative_path, download_name)


def get_topics_citing_upload(file_url: str, uploaders: set[str]) -> list[dict]:
	Reply = frappe.qb.DocType("Discussion Reply")
	Topic = frappe.qb.DocType("Discussion Topic")
	# Replies are stored as HTML, where an & in the URL is &amp;.
	cited_url = escape(file_url, quote=False)
	replies = (
		frappe.qb.from_(Reply)
		.join(Topic)
		.on(Topic.name == Reply.topic)
		.select(Reply.reply, Topic.reference_doctype, Topic.reference_docname)
		.where(Reply.owner.isin(list(uploaders)) & (Locate(cited_url, Reply.reply) > 0))
		.run(as_dict=True)
	)
	# LOCATE ignores case on MariaDB, and Diagram.png and diagram.png are different files.
	return [reply for reply in replies if cited_url in reply.reply]
