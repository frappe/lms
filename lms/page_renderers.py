"""Custom page renderers for LMS app."""

from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.wrappers import Response

from lms.lms.scorm import serve


class SCORMRenderer(BaseRenderer):
	"""SCORM package files, and the old package URLs that redirect to them."""

	def can_render(self) -> bool:
		return self.path.startswith((serve.PLAY_PREFIX, *serve.LEGACY_PREFIXES))

	def render(self) -> Response:
		return serve.render(self.path)
