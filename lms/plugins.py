"""Renderers for markdown macros in old lessons, and the sign-up page's template."""

from urllib.parse import quote

import frappe
from frappe import _


def youtube_video_renderer(video_id: str) -> str:
	return f"""
    <iframe width="100%" height="400"
        src="https://www.youtube.com/embed/{video_id}"
        title="YouTube video player"
        frameborder="0"
        class="youtube-video
        allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
        allowfullscreen>
    </iframe>
    """


def _pdf_embed(src: str, width: str = "100%", height: str = "700px") -> str:
	"""Server-rendered PDF embed that stays usable on iOS.

	iOS Safari (every iOS browser is WebKit) won't scroll a PDF inside an
	<iframe>: it shows page 1 or nothing. There's no Vue here to mount the
	pdf.js viewer (that's the SPA path), so we degrade gracefully: keep the
	inline <iframe> for desktop and always surface an "Open PDF" link that hands
	the file to the browser's native full-screen viewer, which scrolls on iOS.
	"""
	safe = quote(src, safe="/:?=&%#")
	return f"""
	<div style="display:flex;flex-direction:column;gap:8px">
		<a href="{safe}" target="_blank" rel="noopener"
			style="align-self:flex-start;text-decoration:underline">
			{_("Open PDF in a new tab")} ↗
		</a>
		<iframe src="{safe}#toolbar=0" width="{width}" height="{height}"
			title="PDF" frameborder="0"
			style="border-radius: var(--border-radius-lg)"></iframe>
	</div>
	"""


def embed_renderer(details: str) -> str:
	type = details.split("|||")[0]
	src = details.split("|||")[1]

	if type == "pdf":
		return _pdf_embed(src, width="75%", height="600")

	return f"""
	<iframe width="100%" height="400"
		src="{quote(src, safe='/:?=&#')}"
		title="Embedded Content"
		frameborder="0"
		style="border-radius: var(--border-radius-lg)"
		allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
		allowfullscreen>
	</iframe>
	"""


def video_renderer(src: str) -> str:
	return f"<video controls width='100%' controls controlsList='nodownload'><source src={quote(src)} type='video/mp4'></video>"


def audio_renderer(src: str) -> str:
	return f"<audio width='100%' controls controlsList='nodownload'><source src={quote(src)} type='audio/mp3'></audio>"


def pdf_renderer(src: str) -> str:
	return _pdf_embed(src)


def show_custom_signup() -> str:
	settings = frappe.get_single("LMS Settings")
	if settings.custom_signup_content or settings.user_category:
		return "lms/templates/signup-form.html"
	return "frappe/templates/signup.html"
