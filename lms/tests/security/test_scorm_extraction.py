# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""A package's ZIP is written only into its own staging folder, member by member, after
every name, type and size has been checked; its manifest is parsed with defusedxml."""

import hashlib
import os
import shutil
import stat
import tempfile
import time
import zipfile
from unittest.mock import patch

import frappe

from lms.lms.scorm import package, storage
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.scorm_helpers import MANIFEST_12, ScormPackageMixin, make_package_zip, make_zip
from lms.tests.security.test_archive_expansion_limits import RATIO_BOMB, incompressible, lie_about_size

NS = 'xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2"'


def symlink_member(name="link", target="/etc/passwd"):
	info = zipfile.ZipInfo(name)
	info.external_attr = (stat.S_IFLNK | 0o777) << 16
	return info, target


class UnflaggedName(zipfile.ZipInfo):
	"""UTF-8 bytes without the UTF-8 flag, as many zip tools write them."""

	__slots__ = ()

	def _encodeFilenameFlags(self):
		return self.filename.encode(), self.flag_bits & ~storage.UTF8_FLAG


class TestScormExtraction(ScormPackageMixin, BaseTestUtils):
	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		self.instructor = self._create_user(f"sx-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"])
		self.course = self._create_course(title=f"SCORM Extract {hash}", instructor=self.instructor.name)
		self.staging = os.path.join(storage.get_root(), storage.STAGING)
		self.before = set(os.listdir(self.staging)) if os.path.isdir(self.staging) else set()

	def _record(self, content: bytes):
		doc = frappe.get_doc(
			{
				"doctype": "LMS SCORM Package",
				"course": self.course.name,
				"package_file": self._make_file(content).name,
				"status": "Processing",
			}
		).insert()
		self.addCleanup(shutil.rmtree, storage.get_package_dir(doc.name), True)
		return doc

	def _process(self, content: bytes):
		doc = self._record(content)
		package.process(doc.name)
		return frappe.get_doc("LMS SCORM Package", doc.name)

	def _assert_failed(self, content: bytes, message=""):
		doc = self._process(content)
		self.assertEqual(doc.status, "Failed")
		self.assertIn(message, doc.error)
		self.assertFalse(os.path.exists(storage.get_package_dir(doc.name)))
		after = set(os.listdir(self.staging)) if os.path.isdir(self.staging) else set()
		self.assertEqual(after, self.before, "a refused package left a staging folder")
		return doc

	def test_a_package_extracts_into_its_own_folder_and_reads_its_manifest(self):
		doc = self._process(make_package_zip("player/index.html"))
		self.assertEqual(doc.status, "Ready")
		self.assertEqual(doc.launch_path, "player/index.html")
		self.assertEqual(doc.manifest_path, "imsmanifest.xml")
		self.assertEqual(doc.file_count, 2)
		self.assertEqual(len(doc.sha256), 64)
		self.assertTrue(os.path.isfile(os.path.join(storage.get_package_dir(doc.name), "player/index.html")))

	def test_extraction_computes_only_the_sha256_it_stores(self):
		"""An MD5 of a gigabyte ZIP that nothing reads would double the hashing time."""
		content = make_package_zip()
		doc = self._record(content)
		with patch.object(storage.hashlib, "new", wraps=hashlib.new) as new:
			package.process(doc.name)
		self.assertEqual([call.args[0] for call in new.call_args_list], ["sha256"])
		self.assertEqual(
			frappe.db.get_value(package.DOCTYPE, doc.name, "sha256"), hashlib.sha256(content).hexdigest()
		)

	def test_the_id_comes_from_no_title_or_file_name(self):
		doc = self._record(make_package_zip())
		self.assertRegex(doc.name, r"^[0-9a-f]{20}$")
		self.assertNotIn(self.course.name, doc.name)

	def test_hostile_member_names_are_refused(self):
		for case, name in {
			"zip_slip": "../../evil.html",
			"nested_slip": "a/../../evil.html",
			"absolute": "/tmp/evil.html",
			"drive_letter": "C:/evil.html",
			"windows_slip": "..\\..\\evil.html",
			"windows_nested_slip": "player\\..\\..\\evil.html",
			"windows_drive": "C:\\evil.html",
			"dot_segment": "a/./b.html",
		}.items():
			with self.subTest(case=case):
				self._assert_failed(
					make_package_zip(extra=[(name, "<script>pwn</script>")]), "Invalid file path"
				)

	def test_a_windows_made_package_extracts_into_folders(self):
		"""Windows zip tools write "\\" between folders (GH 1198); assets must land where the
		package's pages ask for them."""
		manifest = MANIFEST_12.format(href="player/index.html")
		doc = self._process(
			make_zip(
				[
					("imsmanifest.xml", manifest),
					("player\\index.html", "<script src=assets/app.js></script>"),
					("player\\assets\\app.js", "1"),
				]
			)
		)
		folder = storage.get_package_dir(doc.name)
		self.assertEqual(doc.status, "Ready", doc.error)
		self.assertEqual(doc.launch_path, "player/index.html")
		self.assertTrue(os.path.isfile(os.path.join(folder, "player", "assets", "app.js")))

	def test_symlinks_and_device_files_are_refused(self):
		fifo = zipfile.ZipInfo("pipe")
		fifo.external_attr = (stat.S_IFIFO | 0o644) << 16
		device = zipfile.ZipInfo("disk")
		device.external_attr = (stat.S_IFBLK | 0o644) << 16
		for case, member in {"symlink": symlink_member(), "fifo": (fifo, ""), "device": (device, "")}.items():
			with self.subTest(case=case):
				self._assert_failed(make_package_zip(extra=[member]), "link or special file")

	def test_a_name_twice_after_normalising_is_refused(self):
		nfc, nfd = "caf\u00e9.html", "cafe\u0301.html"
		self._assert_failed(make_package_zip(extra=[(nfc, "1"), (nfd, "2")]), "twice")

	def test_names_are_stored_as_nfc_utf8_and_macos_metadata_is_skipped(self):
		legacy = UnflaggedName("Gi\u1ea3i.html")
		doc = self._process(
			make_package_zip(
				extra=[
					("cafe\u0301/a.html", "x"),
					(legacy, "y"),
					("__MACOSX/._index.html", "z"),
					(".DS_Store", "z"),
				]
			)
		)
		folder = storage.get_package_dir(doc.name)
		self.assertEqual(doc.status, "Ready")
		self.assertTrue(os.path.isfile(os.path.join(folder, "caf\u00e9", "a.html")))
		self.assertTrue(os.path.isfile(os.path.join(folder, "Gi\u1ea3i.html")))
		self.assertFalse(os.path.exists(os.path.join(folder, "__MACOSX")))
		self.assertFalse(os.path.exists(os.path.join(folder, ".DS_Store")))

	def test_too_many_members_is_refused(self):
		with patch.object(storage, "MAX_MEMBERS", 5):
			self._assert_failed(
				make_package_zip(extra=[(f"p/{i}", b"") for i in range(5)]), "more than 5 files"
			)

	def test_a_member_compressed_past_the_ratio_is_refused(self):
		self._assert_failed(make_package_zip(extra=[("bomb.bin", RATIO_BOMB)]), "compressed too heavily")

	def test_expanding_past_the_total_is_refused(self):
		content = make_zip(
			[("imsmanifest.xml", MANIFEST_12.format(href="a.bin")), ("a.bin", incompressible(80_000))],
			compression=zipfile.ZIP_STORED,
		)
		with patch.object(storage, "get_max_expanded_bytes", return_value=64_000):
			self._assert_failed(content, "expands to more than")

	def test_the_limit_follows_the_sites_max_file_size(self):
		with patch.object(storage, "get_max_file_size", return_value=1024**3):
			self.assertEqual(storage.get_max_expanded_bytes(), 4 * 1024**3)
		with patch.object(storage, "get_max_file_size", return_value=1024):
			self.assertEqual(storage.get_max_expanded_bytes(), storage.MIN_EXPANDED_BYTES)

	def test_an_understated_header_cannot_write_past_the_declared_size(self):
		"""The total check sums header sizes, so it holds only if extraction stops at
		the declared size. zipfile truncates there and then fails the CRC."""
		with tempfile.TemporaryDirectory() as tmp:
			path = os.path.join(tmp, "lie.zip")
			with open(path, "wb") as f:
				f.write(
					make_zip(
						[
							("imsmanifest.xml", MANIFEST_12.format(href="big.bin")),
							("big.bin", incompressible(50_000)),
						],
						compression=zipfile.ZIP_STORED,
					)
				)
			lie_about_size(path, "big.bin", 1_000)
			with open(path, "rb") as f:
				content = f.read()
		self._assert_failed(content)

	def test_extraction_stops_at_its_time_budget(self):
		with patch.object(storage, "MAX_SECONDS", -1):
			self._assert_failed(make_package_zip(), "took too long")

	def test_a_missing_launch_file_fails_with_a_reason(self):
		content = make_zip([("imsmanifest.xml", MANIFEST_12.format(href="missing.html"))])
		self._assert_failed(content, "missing.html")

	def test_a_package_with_no_manifest_fails_with_a_reason(self):
		self._assert_failed(make_zip([("index.html", "x")]), "imsmanifest.xml")

	def test_a_launch_href_outside_the_package_fails(self):
		self._assert_failed(make_package_zip(href="../../../etc/passwd"), "Invalid file path")
		content = make_zip(
			[("imsmanifest.xml", MANIFEST_12.format(href="../../etc/passwd")), ("x.html", "x")]
		)
		self._assert_failed(content, "inside the package")

	def test_the_shallowest_manifest_wins(self):
		content = make_zip(
			[
				("zz/imsmanifest.xml", MANIFEST_12.format(href="index.html")),
				("zz/index.html", "<p>root</p>"),
				("aa/deeper/imsmanifest.xml", MANIFEST_12.format(href="index.html")),
				("aa/deeper/index.html", "<p>deep</p>"),
			]
		)
		self.assertEqual(self._process(content).launch_path, "zz/index.html")

	def test_the_default_organization_item_picks_the_launch_file_and_its_mastery_score(self):
		manifest = (
			f"<manifest {NS}><metadata><schemaversion>1.2</schemaversion></metadata>"
			'<organizations default="o2">'
			'<organization identifier="o1"><item identifierref="r1"/></organization>'
			'<organization identifier="o2"><item identifierref="r2"><adlcp:masteryscore>80</adlcp:masteryscore>'
			"<adlcp:datafromlms>mode=exam</adlcp:datafromlms></item></organization></organizations>"
			'<resources><resource identifier="r1" adlcp:scormtype="sco" href="one.html"/>'
			'<resource identifier="r2" adlcp:scormtype="sco" href="two.html?content=playing"/></resources></manifest>'
		)
		doc = self._process(make_zip([("imsmanifest.xml", manifest), ("one.html", "1"), ("two.html", "2")]))
		self.assertEqual(doc.launch_path, "two.html?content=playing")
		self.assertEqual(doc.mastery_score, 80)
		self.assertEqual(doc.data_from_lms, "mode=exam")
		self.assertEqual(doc.scorm_version, "1.2")

	def test_a_missing_folder_is_rebuilt_from_the_file(self):
		doc = self._process(make_package_zip())
		shutil.rmtree(storage.get_package_dir(doc.name))
		with patch.object(package, "enqueue_processing") as enqueue:
			self.assertEqual(package.ensure_extracted(frappe._dict(doc.as_dict())), "Processing")
		enqueue.assert_called_once_with(doc.name)

		package.process(doc.name)
		self.assertTrue(os.path.isfile(os.path.join(storage.get_package_dir(doc.name), "index.html")))
		self.assertEqual(frappe.db.get_value("LMS SCORM Package", doc.name, "status"), "Ready")

	def test_a_package_larger_than_a_chunk_is_checked_hashed_and_extracted_without_reading_it_whole(self):
		body = os.urandom(storage.CHUNK_BYTES * 3 + 7)
		content = make_zip(
			[
				("imsmanifest.xml", MANIFEST_12.format(href="index.html")),
				("index.html", "x"),
				("media.bin", body),
			],
			compression=zipfile.ZIP_STORED,
		)
		file_name = self._make_file(content).name
		read_whole = AssertionError("the ZIP was read into memory")
		with (
			patch("frappe.core.doctype.file.file.File.get_content", side_effect=read_whole),
			patch("frappe.core.doctype.file.file_v1.FileV1._read_content", side_effect=read_whole),
			patch("frappe.core.doctype.file.file_v2.FileV2._read_content", side_effect=read_whole),
		):
			name = package.attach(self.course.name, file_name)
			self.addCleanup(shutil.rmtree, storage.get_package_dir(name), True)
			package.process(name)
			shutil.rmtree(storage.get_package_dir(name))
			package.process(name)

		doc = frappe.get_doc("LMS SCORM Package", name)
		self.assertEqual((doc.status, doc.error), ("Ready", None))
		self.assertEqual(doc.sha256, hashlib.sha256(content).hexdigest())
		with open(os.path.join(storage.get_package_dir(name), "media.bin"), "rb") as f:
			self.assertEqual(f.read(), body)


class TestScormManifestParsing(BaseTestUtils):
	"""A hostile imsmanifest.xml must not read files or expand without bound."""

	def _parse(self, xml):
		return package.parse_manifest(xml.encode())

	def test_an_external_entity_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "manifest could not be read"):
			self._parse(
				'<?xml version="1.0"?>\n'
				'<!DOCTYPE manifest [ <!ENTITY xxe SYSTEM "file:///etc/hostname"> ]>\n'
				f'<manifest {NS}><resource adlcp:scormtype="sco" href="&xxe;"/></manifest>'
			)

	def test_entity_amplification_is_refused_quickly(self):
		entities = '<!ENTITY a "AAAAAAAAAA">\n'
		previous = "a"
		for i in range(1, 8):
			current = chr(ord("a") + i)
			entities += f'<!ENTITY {current} "{("&" + previous + ";") * 10}">\n'
			previous = current
		start = time.time()
		with self.assertRaisesRegex(frappe.ValidationError, "manifest could not be read"):
			self._parse(
				f'<?xml version="1.0"?>\n<!DOCTYPE manifest [\n{entities}]>\n'
				f'<manifest {NS}><resource adlcp:scormtype="sco" href="&{previous};"/></manifest>'
			)
		self.assertLess(time.time() - start, 5)

	def test_a_manifest_linked_outside_the_package_is_refused(self):
		with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as root:
			target = os.path.join(outside, "imsmanifest.xml")
			with open(target, "w") as file:
				file.write("<manifest/>")
			os.symlink(target, os.path.join(root, "imsmanifest.xml"))

			with self.assertRaisesRegex(frappe.ValidationError, "inside the package"):
				package.read_manifest(root)
