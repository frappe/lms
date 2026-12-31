"""Reading a package's imsmanifest.xml."""

import os
import posixpath
from urllib.parse import unquote
from xml.etree.ElementTree import Element

import frappe
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring
from frappe import _

MANIFEST = "imsmanifest.xml"


MAX_MANIFEST_BYTES = 5 * 1024 * 1024


def read_manifest(root: str) -> dict:
	"""The launch path, version, mastery score and launch data of the shallowest manifest."""
	manifest_path = find_manifest(root)
	if not manifest_path:
		frappe.throw(_("The package has no {0}.").format(MANIFEST))
	path = os.path.realpath(os.path.join(root, manifest_path))
	if os.path.commonpath((os.path.realpath(root), path)) != os.path.realpath(root):
		frappe.throw(_("The manifest must be inside the package."))
	if os.path.getsize(path) > MAX_MANIFEST_BYTES:
		frappe.throw(_("The package's manifest is too large."))
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal - resolved inside the package above
	with open(path, "rb") as f:
		manifest = parse_manifest(f.read())

	launch_path = join_launch_path(posixpath.dirname(manifest_path), manifest.pop("href"))
	if not os.path.isfile(os.path.join(root, unquote(launch_path.split("?")[0].split("#")[0]))):
		frappe.throw(_("The launch file {0} is not in the package.").format(frappe.bold(launch_path)))
	return {**manifest, "manifest_path": manifest_path, "launch_path": launch_path}


def find_manifest(root: str) -> str | None:
	"""The shallowest imsmanifest.xml, the first by path among equals."""
	found = [
		os.path.relpath(os.path.join(folder, MANIFEST), root).replace(os.sep, "/")
		for folder, _dirs, files in os.walk(root)
		if MANIFEST in files
	]
	return min(found, key=lambda path: (path.count("/"), path), default=None)


def join_launch_path(folder: str, href: str) -> str:
	path, mark, rest = href.partition("?") if "?" in href else href.partition("#")
	joined = posixpath.normpath(posixpath.join(folder, path))
	# read_manifest and serve decode the path before they open it.
	launch = posixpath.normpath(unquote(joined))
	if launch.startswith(("../", "/")) or launch == "..":
		frappe.throw(_("The launch file must be inside the package."))
	return joined + mark + rest


def parse_manifest(xml: bytes) -> dict:
	"""defusedxml refuses entities and external references, so a manifest can neither read
	files nor expand without bound."""
	try:
		root = fromstring(xml)
	except (DefusedXmlException, ParseError) as e:
		frappe.throw(
			_("The package's manifest could not be read: {0}").format(frappe.utils.escape_html(str(e)))
		)
	item, resource = find_launch(root)
	if resource is None:
		frappe.throw(_("The package's manifest names no launch file."))
	return {
		"href": resource.get("href"),
		"scorm_version": get_scorm_version(root),
		"mastery_score": get_mastery_score(item),
		"data_from_lms": child_text(item, "datafromlms"),
	}


def find_launch(root: Element) -> tuple[Element | None, Element | None]:
	"""The first item of the default organization and its resource; else the first SCO."""
	resources = {r.get("identifier"): r for r in descendants(root, "resource") if r.get("href")}
	organizations = next(iter(descendants(root, "organizations")), None)
	default = organizations.get("default") if organizations is not None else None
	organization_list = descendants(root, "organization")
	chosen = next((o for o in organization_list if o.get("identifier") == default), None)
	for item in descendants(chosen if chosen is not None else root, "item"):
		if item.get("identifierref") in resources:
			return item, resources[item.get("identifierref")]
	sco = next((r for r in resources.values() if (attribute(r, "scormtype") or "").lower() == "sco"), None)
	return None, sco


def get_scorm_version(root: Element) -> str:
	version = child_text(root, "schemaversion", deep=True) or ""
	if "2004" in version or "1.3" in version:
		return "2004"
	return "1.2" if "1.2" in version else "Unknown"


def get_mastery_score(item: Element | None) -> float:
	"""SCORM 1.2 masteryscore, or a 2004 primary objective's minNormalizedMeasure, out of 100;
	0 when there is none."""
	if item is None:
		return 0
	score = child_text(item, "masteryscore")
	if score:
		return frappe.utils.flt(score)
	for objective in descendants(item, "primaryObjective"):
		measure = child_text(objective, "minNormalizedMeasure", deep=True)
		if measure and (objective.get("satisfiedByMeasure") or "").lower() == "true":
			return frappe.utils.flt(measure) * 100
	return 0


def local_name(name: str) -> str:
	return name.rsplit("}", 1)[-1]


def descendants(element: Element, name: str) -> list[Element]:
	return [e for e in element.iter() if isinstance(e.tag, str) and local_name(e.tag) == name]


def attribute(element: Element, name: str) -> str | None:
	return next((v for k, v in element.attrib.items() if local_name(k).lower() == name), None)


def child_text(element: Element | None, name: str, deep: bool = False) -> str | None:
	if element is None:
		return None
	children = element.iter() if deep else list(element)
	found = next(
		(c for c in children if isinstance(c.tag, str) and local_name(c.tag).lower() == name.lower()), None
	)
	if found is None:
		return None
	return (found.text or "").strip() or None
