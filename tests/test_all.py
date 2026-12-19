"""Tests for the Venatus companion scripts and the file signature data.

Run from the repository root:
    python -m unittest discover -s tests -v

Standard library only. Tests for scripts that need numpy, Pillow or z3 are skipped when those are not installed.
Sample files are built in a temporary folder, so nothing is written into the repository.
"""
import bz2
import gzip
import hashlib
import importlib.util
import io
import json
import lzma
import math
import os
import plistlib
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import unittest.mock
import wave
import zipfile
import zlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPTS = os.path.join(ROOT, "scripts")
DB_PATH = os.path.join(ROOT, "data", "file-signatures.json")


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, SCRIPTS)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(SCRIPTS)
    return module


def run_script(name, *args, cwd):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, name), *args],
                          cwd=cwd, capture_output=True, text=True, timeout=120)


def png_chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def tiny_png():
    rows = b"".join(b"\x00" + bytes([x * 16 % 256, 0, 0]) * 4 for x in range(4))
    ihdr = struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr)
            + png_chunk(b"IDAT", zlib.compress(rows)) + png_chunk(b"IEND", b""))


def tiny_jpeg():
    """Not a viewable image, but it has the real marker structure: SOI, one segment, SOS, scan data, EOI."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sos = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00"
    scan = b"\x12\x34\xff\x00\x56\x78"  # FF 00 is a stuffed byte, not a marker
    return b"\xff\xd8" + app0 + sos + scan + b"\xff\xd9"


class SignatureData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DB_PATH, encoding="utf-8") as f:
            cls.db = json.load(f)

    def test_ids_are_unique_and_slugs(self):
        ids = [e["id"] for e in self.db]
        self.assertEqual(len(ids), len(set(ids)))
        for i in ids:
            self.assertRegex(i, r"^[a-z0-9_]+$")

    def test_every_entry_is_well_formed(self):
        for e in self.db:
            with self.subTest(id=e["id"]):
                self.assertTrue(e["name"] and e["notes"] and e["category"])
                self.assertIsInstance(e["mime"], str)  # empty when the format has no registered media type
                self.assertTrue(e["magic"])
                for m in e["magic"]:
                    self.assertIsInstance(m["offset"], int)
                    self.assertGreaterEqual(m["offset"], 0)
                    self.assertRegex(m["hex"], r"^([0-9A-F]{2})( [0-9A-F]{2})*$")
                if e["trailer"]:
                    self.assertRegex(e["trailer"], r"^([0-9A-F]{2})( [0-9A-F]{2})*$")

    def test_tested_flags_are_consistent(self):
        for e in self.db:
            with self.subTest(id=e["id"]):
                if e["tested"]:
                    # formats with no file extension (a registry hive, say) must name the tool that made the sample
                    self.assertTrue(e["extensions"] or e["id"].startswith("zlib_") or e.get("testedWith"))
                if e["trailer"] is None:
                    self.assertIsNone(e["trailerTested"])
                if e["trailerTested"]:
                    self.assertTrue(e["tested"])
                if "testedWith" in e:
                    self.assertTrue(e["tested"])
                    self.assertTrue(e["testedWith"].strip())

    def test_no_two_entries_share_the_same_header(self):
        seen = {}
        for e in self.db:
            key = tuple((m["offset"], m["hex"]) for m in e["magic"])
            self.assertNotIn(key, seen, f"{e['id']} duplicates {seen.get(key)}")
            seen[key] = e["id"]


class SigscanIdentifiesRealFormats(unittest.TestCase):
    """Build real files with the standard library and check that sigscan names them at offset 0."""

    @classmethod
    def setUpClass(cls):
        cls.sigscan = load_module("sigscan")
        cls.db = cls.sigscan.load_signatures()

    def ids_at_start(self, data):
        return {h["id"] for h in self.sigscan.scan(data, self.db, min_bytes=2, start_only=True)}

    def assert_identified(self, data, expected_id):
        self.assertIn(expected_id, self.ids_at_start(data))

    def test_png(self):
        self.assert_identified(tiny_png(), "png")

    def test_jpeg(self):
        self.assert_identified(tiny_jpeg(), "jpeg")

    def test_gzip(self):
        self.assert_identified(gzip.compress(b"hello"), "gzip")

    def test_bzip2(self):
        self.assert_identified(bz2.compress(b"hello"), "bzip2")

    def test_xz(self):
        self.assert_identified(lzma.compress(b"hello", format=lzma.FORMAT_XZ), "xz")

    def test_zip_and_empty_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.txt", b"hello")
        self.assert_identified(buf.getvalue(), "zip")
        empty = io.BytesIO()
        with zipfile.ZipFile(empty, "w"):
            pass
        self.assert_identified(empty.getvalue(), "zip_empty")

    def test_tar_uses_offset_257(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as t:
            info = tarfile.TarInfo("a.txt")
            info.size = 5
            t.addfile(info, io.BytesIO(b"hello"))
        self.assert_identified(buf.getvalue(), "tar")

    def test_sqlite(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            con = sqlite3.connect(path)
            con.execute("create table t (a)")
            con.commit()
            con.close()
            with open(path, "rb") as f:
                self.assert_identified(f.read(), "sqlite")

    def test_wav_needs_both_checks(self):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 100)
        self.assert_identified(buf.getvalue(), "wav")
        # RIFF alone, with a different form type, must not be called WAV
        self.assertNotIn("wav", self.ids_at_start(b"RIFF\x24\x00\x00\x00AVI LIST"))

    def test_binary_plist(self):
        self.assert_identified(plistlib.dumps({"a": 1}, fmt=plistlib.FMT_BINARY), "bplist")

    def test_zlib_header_variants(self):
        data = b"hello hello hello hello" * 20
        self.assert_identified(zlib.compress(data, 9), "zlib_best")
        self.assert_identified(zlib.compress(data, 6), "zlib_default")
        self.assert_identified(zlib.compress(data, 3), "zlib_fast")
        self.assert_identified(zlib.compress(data, 1), "zlib_low")

    def test_small_hand_built_headers(self):
        self.assert_identified(b"%PDF-1.4\n%%EOF\n", "pdf")
        self.assert_identified(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;", "gif89a")
        self.assert_identified(b"\x7fELF\x02\x01\x01" + b"\x00" * 9, "elf")

    def test_non_signature_text_is_not_identified(self):
        self.assertEqual(self.sigscan.scan(b"just some plain text\n" * 4, self.db, min_bytes=4, start_only=True), [])


class MysteryFile(unittest.TestCase):
    """make_mystery.py, sigscan.py, carve_demo.py and entropy_profile.py working together."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = cls.tmp.name
        result = run_script("make_mystery.py", cwd=cls.dir)
        assert result.returncode == 0, result.stderr
        cls.make_output = result.stdout
        cls.path = os.path.join(cls.dir, "mystery.bin")
        with open(cls.path, "rb") as f:
            cls.data = f.read()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def layout(self):
        """Parse the offset table printed by make_mystery.py, so tests never hard-code zlib-dependent sizes."""
        rows = {}
        for line in self.make_output.splitlines():
            m = re.match(r"^(.+?)\s{2,}(\d+)\s+0x[0-9a-f]+\s+(\d+)$", line)
            if m:
                # "padding" appears twice; keep the first one under its own name
                rows.setdefault(m.group(1).strip(), (int(m.group(2)), int(m.group(3))))
        return rows

    def test_layout_adds_up_to_the_file_size(self):
        total = 0
        count = 0
        for line in self.make_output.splitlines():
            m = re.match(r"^(.+?)\s{2,}(\d+)\s+0x[0-9a-f]+\s+(\d+)$", line)
            if m:
                total += int(m.group(3))
                count += 1
        self.assertEqual(count, 8)
        self.assertEqual(total, len(self.data))

    def test_build_is_reproducible(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_script("make_mystery.py", cwd=d).returncode, 0)
            with open(os.path.join(d, "mystery.bin"), "rb") as f:
                again = f.read()
        self.assertEqual(hashlib.sha256(again).hexdigest(), hashlib.sha256(self.data).hexdigest())

    def test_sigscan_finds_each_embedded_file_at_its_real_offset(self):
        rows = self.layout()
        result = run_script("sigscan.py", self.path, "--min-bytes", "3", "--json", cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        hits = json.loads(result.stdout)
        by_id_offsets = {}
        for h in hits:
            by_id_offsets.setdefault(h["id"], set()).add(h["offset"])
        self.assertIn(rows["PNG image"][0], by_id_offsets["png"])
        self.assertIn(rows["gzip data"][0], by_id_offsets["gzip"])
        self.assertIn(rows["ZIP archive"][0], by_id_offsets["zip"])

    def test_sigscan_default_threshold_skips_three_byte_signatures(self):
        result = run_script("sigscan.py", self.path, "--json", cwd=self.dir)
        ids = {h["id"] for h in json.loads(result.stdout)}
        self.assertIn("png", ids)
        self.assertNotIn("gzip", ids)

    def test_carve_demo_validates_all_three_files(self):
        result = run_script("carve_demo.py", self.path, cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("IHDR checksum ok", result.stdout)
        self.assertIn("decompresses to", result.stdout)
        self.assertIn("integrity ok", result.stdout)
        rows = self.layout()
        carved = {name for name in os.listdir(self.dir) if name.startswith("carved_")}
        self.assertEqual(carved, {f"carved_{rows['PNG image'][0]}.png",
                                  f"carved_{rows['gzip data'][0]}.gz",
                                  f"carved_{rows['ZIP archive'][0]}.zip"})
        png_size = os.path.getsize(os.path.join(self.dir, f"carved_{rows['PNG image'][0]}.png"))
        self.assertEqual(png_size, rows["PNG image"][1])

    def test_entropy_profile_separates_text_padding_and_random(self):
        rows = self.layout()
        result = run_script("entropy_profile.py", self.path, "512", cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        values = {}
        for line in result.stdout.splitlines()[1:]:
            parts = line.split()
            values[int(parts[0])] = float(parts[1])
        random_start = rows["random bytes"][0]
        random_block = ((random_start // 512) + 2) * 512  # a block fully inside the random region
        self.assertGreater(values[random_block], 7.5)
        # the first block is a text banner followed by the start of the PNG, so it sits well below random data
        self.assertLess(values[0], values[random_block] - 1.0)
        # the block that holds the 0xFF padding and the end of the gzip data is clearly structured
        self.assertLess(min(values.values()), 5.0)


class TrailingBytes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = cls.tmp.name

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_clean_files_exit_zero(self):
        a = self.write("clean.jpg", tiny_jpeg())
        b = self.write("clean.png", tiny_png())
        result = run_script("trailing_bytes.py", a, b, cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(len(re.findall(r", clean$", result.stdout, re.M)), 2)

    def test_appended_data_is_reported_and_exit_code_is_one(self):
        secret = b"PK\x03\x04 hidden payload"
        a = self.write("tampered.jpg", tiny_jpeg() + secret)
        b = self.write("tampered.png", tiny_png() + secret)
        for path in (a, b):
            with self.subTest(path=os.path.basename(path)):
                result = run_script("trailing_bytes.py", path, cwd=self.dir)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"{len(secret)} trailing bytes", result.stdout)

    def test_jpeg_end_ignores_a_fake_eoi_inside_a_segment(self):
        mod = load_module("trailing_bytes")
        data = tiny_jpeg()
        self.assertEqual(mod.jpeg_end(data), len(data))
        self.assertEqual(mod.jpeg_end(data + b"\xff\xd9" + b"x" * 10), len(data))

    def test_non_images_raise_a_clear_error(self):
        mod = load_module("trailing_bytes")
        with self.assertRaises(ValueError):
            mod.png_end(b"not a png at all")

    def test_evidence_log_records_hashes_and_offsets(self):
        secret = b"hidden payload"
        base = tiny_png()
        path = self.write("case.png", base + secret)
        result = run_script("evidence_log.py", path, cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        self.assertIn(hashlib.sha256(base + secret).hexdigest(), out)
        self.assertIn(hashlib.sha256(secret).hexdigest(), out)
        self.assertIn(f"byte offset {len(base)}", out)
        self.assertIn(f"trailing bytes:     {len(secret)}", out)


SOS = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00"


class JpegAndPngEdgeCases(unittest.TestCase):
    """Damaged and unusual files. Each must give a clear ValueError or the right answer, never a crash."""

    @classmethod
    def setUpClass(cls):
        cls.tb = load_module("trailing_bytes")

    def test_jpeg_ending_in_fill_bytes(self):
        for data in (b"\xff\xd8\xff\xff", b"\xff\xd8\xff\xff\xff\xff"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.tb.jpeg_end(data)

    def test_jpeg_cut_off_inside_a_segment_header(self):
        for data in (b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe0\x00"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.tb.jpeg_end(data)

    def test_jpeg_segment_length_must_be_at_least_two(self):
        for length in (0, 1):
            data = b"\xff\xd8\xff\xe0" + struct.pack(">H", length) + b"\xff\xd9"
            with self.subTest(length=length), self.assertRaisesRegex(ValueError, "invalid segment length"):
                self.tb.jpeg_end(data)

    def test_jpeg_fill_bytes_before_a_restart_marker(self):
        for fill in (b"\xff", b"\xff\xff\xff"):
            data = b"\xff\xd8" + SOS + b"\x12" + fill + b"\xff\xd0\x34\x56\xff\xd9"
            with self.subTest(fill_bytes=len(fill)):
                self.assertEqual(self.tb.jpeg_end(data), len(data))

    def test_jpeg_fill_bytes_before_the_end_marker(self):
        data = b"\xff\xd8" + SOS + b"\x12\x34\xff\xff\xff\xd9"
        self.assertEqual(self.tb.jpeg_end(data), len(data))

    def test_jpeg_data_after_the_end_marker_is_not_counted(self):
        data = b"\xff\xd8" + SOS + b"\x12\xff\xff\xd0\x56\xff\xd9"
        self.assertEqual(self.tb.jpeg_end(data + b"trailing"), len(data))

    def test_png_with_a_cut_off_iend_chunk(self):
        png = tiny_png()
        for data in (png[:-1], png[:-4]):  # the checksum is cut short
            with self.subTest(cut=len(png) - len(data)), self.assertRaisesRegex(ValueError, "truncated"):
                self.tb.png_end(data)
        with self.assertRaises(ValueError):  # almost the whole chunk is gone, so no IEND header is left to read
            self.tb.png_end(png[:-11])

    def test_png_with_an_oversized_chunk_length(self):
        png = tiny_png()
        bogus = png[:-12] + struct.pack(">I", 99999) + b"IEND" + b"\x00" * 4
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.tb.png_end(bogus)

    def test_png_without_an_iend_chunk(self):
        with self.assertRaisesRegex(ValueError, "no IEND"):
            self.tb.png_end(tiny_png()[:-12])


class CommandLineBehaviour(unittest.TestCase):
    """Missing arguments and bad input give a short message and a non-zero exit code, not a traceback."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = cls.tmp.name
        cls.junk = os.path.join(cls.dir, "notes.txt")
        with open(cls.junk, "wb") as f:
            f.write(b"this is not an image\n" * 5)
        cls.cut_png = os.path.join(cls.dir, "cut.png")
        with open(cls.cut_png, "wb") as f:
            f.write(tiny_png()[:-2])
        cls.tampered = os.path.join(cls.dir, "tampered.png")
        with open(cls.tampered, "wb") as f:
            f.write(tiny_png() + b"extra")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def assert_clean_failure(self, result, code=2):
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(result.stderr.strip())

    def test_every_script_explains_itself_when_given_no_arguments(self):
        for script in ("trailing_bytes.py", "evidence_log.py", "carve_demo.py", "entropy_profile.py"):
            with self.subTest(script=script):
                result = run_script(script, cwd=self.dir)
                self.assert_clean_failure(result)
                self.assertIn("usage", result.stderr)

    def test_trailing_bytes_rejects_non_images(self):
        self.assert_clean_failure(run_script("trailing_bytes.py", self.junk, cwd=self.dir))

    def test_trailing_bytes_reports_a_cut_off_png_without_a_negative_count(self):
        result = run_script("trailing_bytes.py", self.cut_png, cwd=self.dir)
        self.assert_clean_failure(result)
        self.assertNotIn("-", result.stdout)

    def test_trailing_bytes_exit_code_one_wins_over_a_bad_file(self):
        result = run_script("trailing_bytes.py", self.junk, self.tampered, cwd=self.dir)
        self.assertEqual(result.returncode, 1)
        self.assertIn("5 trailing bytes", result.stdout)
        self.assertIn("cannot analyze", result.stderr)

    def test_trailing_bytes_reports_a_missing_file(self):
        result = run_script("trailing_bytes.py", os.path.join(self.dir, "missing.jpg"), cwd=self.dir)
        self.assert_clean_failure(result)

    def test_evidence_log_rejects_non_images(self):
        self.assert_clean_failure(run_script("evidence_log.py", self.junk, cwd=self.dir))

    def test_entropy_profile_rejects_bad_block_sizes(self):
        for size in ("0", "-5", "abc"):
            with self.subTest(block_size=size):
                self.assert_clean_failure(run_script("entropy_profile.py", self.junk, size, cwd=self.dir))

    def test_entropy_of_identical_bytes_prints_as_zero_not_negative_zero(self):
        path = os.path.join(self.dir, "padding.bin")
        with open(path, "wb") as f:
            f.write(b"\x00" * 1024 + b"\xff" * 1024)
        result = run_script("entropy_profile.py", path, "512", cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("-0.00", result.stdout)
        self.assertEqual(len(re.findall(r"\s0\.00\s", result.stdout)), 4)


class CarveDemoFalsePositives(unittest.TestCase):
    """carve_demo must skip chance matches and damaged files, and still find the real ones."""

    @classmethod
    def setUpClass(cls):
        cls.real_gzip = gzip.compress(b"setting=1\n" * 30, mtime=0)

    def carve(self, blob):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "blob.bin")
            with open(path, "wb") as f:
                f.write(blob)
            result = run_script("carve_demo.py", path, cwd=d)
            carved = {}
            for name in os.listdir(d):
                if name.startswith("carved_"):
                    with open(os.path.join(d, name), "rb") as f:
                        carved[name] = f.read()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result, carved

    def test_a_chance_gzip_header_before_the_real_stream(self):
        decoy = b"\x1f\x8b\x08\x00\xde\xad\xbe\xef" + b"\x00" * 30
        blob = b"\x00" * 50 + decoy + b"\xff" * 20 + self.real_gzip + b"tail"
        _, carved = self.carve(blob)
        self.assertEqual(list(carved.values()), [self.real_gzip])
        self.assertEqual(list(carved)[0], f"carved_{blob.index(self.real_gzip)}.gz")

    def test_a_truncated_gzip_stream_is_skipped(self):
        result, carved = self.carve(b"\x00" * 20 + self.real_gzip[:-6])
        self.assertEqual(carved, {})
        self.assertIn("no valid embedded files found", result.stdout)

    def test_a_truncated_png_is_skipped(self):
        result, carved = self.carve(b"\x00" * 20 + tiny_png()[:-5])
        self.assertEqual(carved, {})
        self.assertIn("no valid embedded files found", result.stdout)

    def test_a_png_with_an_oversized_chunk_is_skipped(self):
        png = tiny_png()
        bogus = png[:-12] + struct.pack(">I", 99999) + b"IEND" + b"\x00" * 4
        _, carved = self.carve(b"\x00" * 20 + bogus)
        self.assertEqual(carved, {})

    def test_a_valid_gzip_stream_inside_a_png_is_not_carved_separately(self):
        png = (b"\x89PNG\r\n\x1a\n"
               + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
               + png_chunk(b"tEXt", b"k\x00" + self.real_gzip)
               + png_chunk(b"IEND", b""))
        _, carved = self.carve(b"\x00" * 10 + png)
        self.assertEqual(list(carved), ["carved_10.png"])
        self.assertEqual(carved["carved_10.png"], png)

    def test_a_zip_end_record_that_appears_inside_stored_data(self):
        fake_end_record = b"PK\x05\x06" + b"\x00" * 18
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            z.writestr("a.bin", b"A" * 50 + fake_end_record + b"B" * 50)
            z.writestr("b.txt", b"second entry")
        real_zip = buf.getvalue()
        result, carved = self.carve(b"\x00" * 40 + real_zip + b"\x00" * 40)
        self.assertEqual(list(carved), ["carved_40.zip"])
        self.assertEqual(carved["carved_40.zip"], real_zip)
        self.assertIn("integrity ok", result.stdout)

    def test_the_second_zip_entry_is_not_reported_as_a_second_archive(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.txt", b"one")
            z.writestr("b.txt", b"two")
        _, carved = self.carve(buf.getvalue())
        self.assertEqual(len(carved), 1)


class SigscanStartOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sigscan = load_module("sigscan")
        cls.db = cls.sigscan.load_signatures()

    def samples(self):
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w", format=tarfile.USTAR_FORMAT) as t:
            info = tarfile.TarInfo("a.txt")
            info.size = 5
            t.addfile(info, io.BytesIO(b"hello"))
        mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2mp41"
        return {"png": tiny_png(), "tar": tar.getvalue(), "mp4": mp4, "gzip": gzip.compress(b"x" * 100)}

    def test_start_only_equals_a_full_scan_filtered_to_offset_zero(self):
        for name, data in self.samples().items():
            with self.subTest(sample=name):
                full = sorted(h["id"] for h in self.sigscan.scan(data, self.db, min_bytes=2) if h["offset"] == 0)
                quick = sorted(h["id"] for h in self.sigscan.scan(data, self.db, min_bytes=2, start_only=True))
                self.assertEqual(full, quick)
                self.assertIn(name, quick)

    def test_start_only_works_for_signatures_that_do_not_begin_at_offset_zero(self):
        data = self.samples()
        for name in ("tar", "mp4"):
            with self.subTest(sample=name):
                ids = [h["id"] for h in self.sigscan.scan(data[name], self.db, min_bytes=2, start_only=True)]
                self.assertIn(name, ids)

    def test_start_only_ignores_a_signature_that_appears_later_in_the_file(self):
        data = b"plain text first\n" + tiny_png()
        self.assertNotIn("png", [h["id"] for h in self.sigscan.scan(data, self.db, min_bytes=2, start_only=True)])
        self.assertIn("png", [h["id"] for h in self.sigscan.scan(data, self.db, min_bytes=2)])

    def test_json_output_warns_on_stderr_when_hits_are_cut_off(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "many.bin")
            with open(path, "wb") as f:
                f.write(b"PK\x03\x04" * 300)
            result = run_script("sigscan.py", path, "--json", "--limit", "5", cwd=d)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(json.loads(result.stdout)), 5)
        self.assertIn("more hits not shown", result.stderr)


def have_numpy_and_pillow():
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


@unittest.skipUnless(have_numpy_and_pillow(), "numpy and Pillow are not installed")
class NumpyDemos(unittest.TestCase):
    def test_recompress_demo_runs(self):
        with tempfile.TemporaryDirectory() as d:
            result = run_script("recompress_demo.py", cwd=d)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip())

    def test_toy_text_watermark_runs(self):
        with tempfile.TemporaryDirectory() as d:
            result = run_script("toy_text_watermark.py", cwd=d)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip())


@unittest.skipUnless(importlib.util.find_spec("PIL") is not None, "Pillow is not installed")
class JpegDctDemo(unittest.TestCase):
    def make_cover(self, folder):
        import random
        from PIL import Image
        rng = random.Random(3)
        im = Image.new("RGB", (96, 96))
        px = im.load()
        for y in range(96):
            for x in range(96):
                px[x, y] = tuple(max(0, min(255, base + rng.randint(-25, 25)))
                                 for base in (x * 2, y * 2, (x + y)))
        path = os.path.join(folder, "cover.jpg")
        im.save(path, "JPEG", quality=85)
        return path

    def test_embed_and_extract_round_trip(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            cover = self.make_cover(d)
            stego = os.path.join(d, "stego.jpg")
            result = run_script("jpeg_dct_demo.py", "embed", cover, stego, "meet at the old bridge", cwd=d)
            self.assertEqual(result.returncode, 0, result.stderr)
            # The stego file keeps its length and still opens as an image.
            self.assertEqual(os.path.getsize(cover), os.path.getsize(stego))
            Image.open(stego).load()
            result = run_script("jpeg_dct_demo.py", "extract", stego, cwd=d)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "meet at the old bridge")

    def test_extract_from_clean_image_finds_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            cover = self.make_cover(d)
            result = run_script("jpeg_dct_demo.py", "extract", cover, cwd=d)
            self.assertEqual(result.returncode, 1)

    def test_message_too_long_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            cover = self.make_cover(d)
            result = run_script("jpeg_dct_demo.py", "embed", cover, os.path.join(d, "x.jpg"), "a" * 5000, cwd=d)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(os.path.exists(os.path.join(d, "x.jpg")))

    def test_non_jpeg_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "not.jpg")
            with open(path, "wb") as f:
                f.write(tiny_png())
            result = run_script("jpeg_dct_demo.py", "info", path, cwd=d)
            self.assertEqual(result.returncode, 2)


@unittest.skipUnless(have_numpy_and_pillow(), "numpy and Pillow are not installed")
class AudioCodes(unittest.TestCase):
    """morse.py, dtmf.py and sstv.py, each reading audio that it made itself."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def ok(self, *command):
        result = run_script(*command, cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip().splitlines()

    def test_morse_round_trip_including_words_with_only_dashes(self):
        for text in ("MEET AT DAWN", "TOM", "MOTTO", "E"):
            with self.subTest(text=text):
                self.ok("morse.py", "make", text, "m.wav", "20")
                self.assertEqual(self.ok("morse.py", "read", "m.wav")[-1], text)

    def test_morse_uses_the_requested_tone(self):
        self.ok("morse.py", "make", "SOS", "m.wav", "25", "700")
        first, last = self.ok("morse.py", "read", "m.wav")
        self.assertIn("tone 700 Hz", first)
        self.assertEqual(last, "SOS")

    def test_dtmf_reads_all_sixteen_keys(self):
        keys = "1234567890*#ABCD"
        self.ok("dtmf.py", "make", keys, "k.wav")
        self.assertEqual(self.ok("dtmf.py", "read", "k.wav"), [keys])

    def test_readers_refuse_stereo(self):
        with wave.open(os.path.join(self.dir, "stereo.wav"), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00" * 3200)
        for command in (("morse.py", "read", "stereo.wav"), ("dtmf.py", "read", "stereo.wav"),
                        ("sstv.py", "decode", "stereo.wav", "out.png")):
            with self.subTest(script=command[0]):
                result = run_script(*command, cwd=self.dir)
                self.assertEqual(result.returncode, 1)
                self.assertIn("mono 16-bit", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_sstv_round_trip_after_silence_and_slant_correction(self):
        import numpy as np
        from PIL import Image
        colors = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0), (255, 0, 255), (255, 0, 0)]
        card = Image.new("RGB", (320, 256))
        for i, color in enumerate(colors):
            card.paste(color, (i * 320 // 6, 0, (i + 1) * 320 // 6, 256))
        card.save(os.path.join(self.dir, "card.png"))
        self.ok("sstv.py", "encode", "card.png", "s.wav")

        with wave.open(os.path.join(self.dir, "s.wav")) as w:
            rate = w.getframerate()
            x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")

        def save(name, samples):
            with wave.open(os.path.join(self.dir, name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(np.asarray(samples).astype("<i2").tobytes())

        save("late.wav", np.concatenate([np.zeros(rate), x]))  # one second of silence first
        save("fast.wav", np.interp(np.arange(0, len(x) - 1, 1.001), np.arange(len(x)), x))  # 0.1% fast

        def difference(*command):
            self.ok("sstv.py", "decode", *command)
            with Image.open(os.path.join(self.dir, command[1])) as out:
                return np.abs(np.asarray(out, float) - np.asarray(card, float)).mean()

        self.assertLess(difference("late.wav", "late.png"), 3)
        self.assertGreater(difference("fast.wav", "slanted.png"), 20)
        self.assertLess(difference("fast.wav", "fixed.png", "fix"), 5)


class Crackme(unittest.TestCase):
    def test_demo_accepts_only_the_right_key(self):
        mod = load_module("crackme_demo")
        self.assertTrue(mod.check("z3_does_the_math"))
        for wrong in ("z3_does_the_mat", "z3_does_the_matH", "Z3_does_the_math", ""):
            with self.subTest(key=wrong):
                self.assertFalse(mod.check(wrong))

    @unittest.skipUnless(importlib.util.find_spec("z3") is not None, "z3-solver is not installed")
    def test_solver_finds_exactly_one_key(self):
        with tempfile.TemporaryDirectory() as d:
            result = run_script("crackme_solve.py", cwd=d)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["z3_does_the_math -> accepted", "answers found: 1", "last result: unsat"])


class EnigmaSimulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module("enigma")
        cls.order = ("I", "II", "III")

    def test_published_values(self):
        self.assertEqual(self.m.encrypt("AAAAA", self.order), "BDZGO")
        self.assertEqual(self.m.encrypt("AAAAA", self.order, "AAA", "BBB"), "EWTYX")

    def test_double_step(self):
        window = (0, 3, 20)  # ADU
        seen = []
        for _ in range(4):
            window = self.m.step(self.order, window)
            seen.append("".join(chr(65 + v) for v in window))
        self.assertEqual(seen, ["ADV", "AEW", "BFX", "BFY"])

    def test_decryption_is_the_same_operation_and_no_letter_maps_to_itself(self):
        plain = "THEQUICKBROWNFOXJUMPSOVERTHELAZYDOG" * 5
        settings = (("V", "II", "IV"), "QRS", "DKX", "AB CD EF GH IJ")
        cipher = self.m.encrypt(plain, *settings)
        self.assertEqual(self.m.encrypt(cipher, *settings), plain)
        self.assertTrue(all(a != b for a, b in zip(plain, cipher)))

    def test_crib_positions_and_search(self):
        self.assertEqual(self.m.crib_positions("KXAQT", "CAT"), [0])
        cipher = self.m.encrypt("WEATHERREPORT", self.order, "AAF")
        self.assertEqual(list(self.m.search(cipher, "WEATHERREPORT", 0, [self.order])), [(self.order, "AAF")])

    def test_bad_plugboards_are_refused_and_case_does_not_matter(self):
        for plugs in ("AB AC", "AA", "ABC", "A1"):
            with self.subTest(plugs=plugs), self.assertRaises(ValueError):
                self.m.encrypt("HELLO", self.order, plugs=plugs)
        self.assertEqual(self.m.encrypt("ABCD", self.order, plugs="ab cd"),
                         self.m.encrypt("ABCD", self.order, plugs="AB CD"))

    def test_search_uses_known_rings_and_plugs(self):
        cipher = self.m.encrypt("WEATHERREPORT", self.order, "AAF", "BCD", "ER")
        hits = list(self.m.search(cipher, "WEATHERREPORT", 0, [self.order], rings="BCD", plugs="ER"))
        self.assertEqual(hits, [(self.order, "AAF")])


class HillCipher(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module("hill")

    def test_textbook_value_and_round_trip(self):
        key = (3, 3, 2, 5)
        self.assertEqual(self.m.apply(key, "HELP"), "HIAT")
        self.assertEqual(self.m.apply(self.m.inverse(key), "HIAT"), "HELP")

    def test_a_key_without_an_inverse_is_refused(self):
        with self.assertRaisesRegex(ValueError, "no inverse"):
            self.m.inverse((2, 4, 6, 8))

    def test_known_text(self):
        key = (7, 8, 11, 11)
        self.assertEqual(self.m.keys_from_known_text("THEL", self.m.apply(key, "THEL")), [key])
        self.assertEqual(len(self.m.keys_from_known_text("MEET", self.m.apply(key, "MEET"))), 2)

    def test_a_spare_known_letter_is_ignored_not_padded(self):
        key = (7, 8, 11, 11)
        cipher = self.m.apply(key, "THEL")
        self.assertIn(key, self.m.keys_from_known_text("THE", cipher))
        self.assertIn(key, self.m.keys_from_known_text("THE", cipher[:3]))
        with self.assertRaises(ValueError):
            self.m.keys_from_known_text("T", cipher)

    def test_ciphertext_only_attack(self):
        plain = ("THELIGHTHOUSEKEEPERWROTEINTHELOGEVERYEVENINGHENOTEDTHEWINDTHEHEIGHTOFTHEWAVESAND"
                 "THENAMESOFTHESHIPSTHATPASSEDTHEPOINT")
        key = (7, 8, 11, 11)
        self.assertEqual(self.m.crack(self.m.apply(key, plain))[0], key)

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            result = run_script("hill.py", "encrypt", "3", "3", "2", "5", "HELP", cwd=d)
        self.assertEqual(result.stdout.strip(), "HIAT")


@unittest.skipUnless(have_numpy_and_pillow(), "needs numpy and Pillow")
class SharesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import numpy
        cls.np = numpy
        cls.m = load_module("shares")

    def secret(self):
        bits = self.np.ones((20, 30), dtype=self.np.uint8)
        bits[5:15, 8:22] = 0
        return bits

    def test_xor_shares_need_every_piece(self):
        for count in (2, 3, 5):
            made = self.m.split(self.secret(), count)
            self.assertEqual(len(made), count)
            self.assertTrue(self.np.array_equal(self.m.combine(made), self.secret()))
            self.assertFalse(self.np.array_equal(self.m.combine(made[:-1]) if count > 2 else made[0], self.secret()))
        with self.assertRaises(ValueError):
            self.m.split(self.secret(), 1)

    def test_visual_shares_stack_and_xor(self):
        secret = self.secret()
        first, second = self.m.visual(secret)
        self.assertEqual(first.shape, (40, 60))
        self.assertTrue((self.m.blocks(first) == 2).all())
        self.assertTrue((self.m.blocks(second) == 2).all())
        counts = self.m.blocks(self.m.stack([first, second]))
        self.assertTrue(self.np.array_equal(counts, secret * 2))
        big = self.np.repeat(self.np.repeat(secret, 2, 0), 2, 1)
        self.assertTrue(self.np.array_equal(first ^ second, 1 - big))

    def test_sizes_must_match(self):
        with self.assertRaises(ValueError):
            self.m.combine([self.secret(), self.secret()[:, 1:]])

    def test_too_few_shares_and_tiny_pictures_are_errors(self):
        for action in (self.m.combine, self.m.stack):
            for pictures in ([], [self.secret()]):
                with self.assertRaisesRegex(ValueError, "at least 2 shares"):
                    action(pictures)
        with self.assertRaisesRegex(ValueError, "at least 2x2"):
            self.m.inspect(self.secret()[:1])

    def test_transparent_counts_as_white_and_jpeg_is_refused(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "clear.png")
            Image.new("RGBA", (3, 2), (0, 0, 0, 0)).save(path)
            self.assertTrue(self.m.load_bits(path).all())
            with self.assertRaises(ValueError):
                self.m.save_bits(self.secret(), os.path.join(d, "share.jpg"))

    def test_grey_or_colour_input_warns(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            self.m.save_bits(self.secret(), os.path.join(d, "plain.png"))
            Image.new("RGB", (30, 20), (255, 0, 0)).save(os.path.join(d, "red.png"))
            clean = run_script("shares.py", "inspect", "plain.png", cwd=d)
            self.assertEqual(clean.stderr, "")
            red = run_script("shares.py", "inspect", "red.png", cwd=d)
            self.assertEqual(red.returncode, 0)
            self.assertIn("warning: red.png", red.stderr)

    def test_command_line_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            self.m.save_bits(self.secret(), os.path.join(d, "secret.png"))
            self.assertEqual(run_script("shares.py", "split", "secret.png", cwd=d).returncode, 0)
            result = run_script("shares.py", "combine", "split_share1.png", "split_share2.png", "-o", "out.png", cwd=d)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(self.np.array_equal(self.m.load_bits(os.path.join(d, "out.png")), self.secret()))
            self.assertNotEqual(run_script("shares.py", "combine", "secret.png", cwd=d).returncode, 0)


class WebScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module("webscan")

    def values(self, text, suffix=".html"):
        return [value for _, _, value in self.m.scan_text(text, suffix)]

    def test_practice_files_give_every_word_but_the_white_one(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_script("make_webdemo.py", cwd=d).returncode, 0)
            result = run_script("webscan.py", "page.html", "logo.svg", cwd=d)
        self.assertEqual(result.returncode, 0, result.stderr)
        words = ["LANTERN", "COPPER", "MARBLE", "THISTLE", "QUARRY", "FERN",
                 "BEACON", "PEBBLE", "WALNUT", "GINGER", "HAZEL"]
        for word in words:
            self.assertIn(word, result.stdout)
        self.assertNotIn("ORCHARD", result.stdout)

    def test_hiding_rules_match_whole_property_names_and_values(self):
        for css in ("opacity: 0.5", "stroke-opacity: 0", "font-size: 0.8em", "margin-left: -4px"):
            self.assertEqual(self.m.hiding_reasons(css), [], css)
        for css in ("opacity:0", "fill-opacity: 0.0", "font-size: 0px", "text-indent: -9999px"):
            self.assertEqual(len(self.m.hiding_reasons(css)), 1, css)

    def test_line_numbers(self):
        page = "<p>a</p>\n<style>\n/* one */\n.x{display:none}\n</style>\n<script>\n  // two\n</script>\n"
        self.assertEqual([item[0] for item in self.m.scan_text(page, ".html")], [3, 4, 7])

    def test_data_uris_in_attributes_and_styles(self):
        uri = "data:text/plain;base64,aGlkZGVuIHdvcmQ="
        self.assertIn("hidden word", self.values('<img src="%s">' % uri))
        self.assertIn("hidden word", self.values('<p style="background:url(%s)">x</p>' % uri))
        self.assertIn("hidden word", self.values('a{background:url("%s")}' % uri, ".css"))

    def test_css_wrapped_in_cdata_and_upper_case_tags(self):
        svg = "<svg><style><![CDATA[ .a{display:none} ]]></style><text class='a'>word</text></svg>"
        self.assertIn(("hidden <text>, display:none", "word"),
                      [item[1:] for item in self.m.scan_text(svg, ".svg")])
        self.assertIn("word", self.values("<style>P{display:none}</style><p>word</p>"))

    def test_comment_in_a_style_attribute_is_not_a_hiding_rule(self):
        found = self.m.scan_text('<p style="/* display: none */ color: black">seen</p>', ".html")
        self.assertEqual(found, [(1, "CSS comment in style", "display: none")])

    def test_stray_spaces_do_not_spoil_the_whitespace_message(self):
        demo = load_module("make_webdemo")
        text = "first  \n" + demo.add_trailing_space("a\nb\nc\nd", "FERN")
        self.assertIn("FERN", self.values(text))
        with self.assertRaises(ValueError):
            demo.add_trailing_space("a\nb", "FERN")

    def test_multi_line_and_plain_text_payloads(self):
        self.assertIn("line one line two", self.values('<p data-x="bGluZSBvbmUKbGluZSB0d28=">x</p>'))
        self.assertIn("Word is SECRET", self.values('<img src="data:text/plain,Word%20is%20SECRET">'))
        css = """a{background:url('data:image/svg+xml,<svg xmlns="x"><text>Secret</text></svg>')}"""
        self.assertIn('<svg xmlns="x"><text>Secret</text></svg>', self.values(css, ".css"))

    def test_drawing_area_for_nested_and_unsized_svg(self):
        nested = ('<svg viewBox="0 0 100 100"><svg viewBox="0 0 10 10"></svg>'
                  '<text x="50" y="50">visible</text></svg>')
        self.assertEqual([k for _, k, _ in self.m.scan_text(nested, ".svg")], ["SVG <text>"])
        sized = '<svg width="100" height="100"><text x="50" y="500">gone</text></svg>'
        self.assertIn("outside", self.m.scan_text(sized, ".svg")[0][1])

    def test_clipped_and_zero_size_boxes(self):
        for css in ("clip: rect(0, 0, 0, 0)", "clip: rect(0 0 0 0)", "clip-path: inset(50%)",
                    "height: 0; overflow: hidden"):
            self.assertEqual(len(self.m.hiding_reasons(css)), 1, css)
        for css in ("clip-path: inset(5%)", "line-height: 0; overflow: hidden", "width: 0.5em; overflow: hidden"):
            self.assertEqual(self.m.hiding_reasons(css), [], css)

    def test_broken_input_does_not_crash(self):
        for text in ("<!--", "/*", "<svg viewBox='x'><text x='a'>t", "</p></p>", "<style>a{", "\x00\x1b[2J"):
            for suffix in (".html", ".svg", ".css"):
                self.m.scan_text(text, suffix)

    def test_control_characters_are_escaped_on_output(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "x.html"), "wb") as handle:
                handle.write(b"<!-- \x1b[2Jclear -->")
            result = run_script("webscan.py", "x.html", cwd=d)
        self.assertNotIn("\x1b", result.stdout)
        self.assertIn("clear", result.stdout)


class CtfDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module("make_ctf_demo")
        cls.tm = load_module("trailing_bytes")

    def test_output_is_reproducible(self):
        self.assertEqual(self.m.build(), self.m.build())

    def test_png_structure_and_crcs_are_valid(self):
        data = self.m.build()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        pos, kinds = 8, []
        while pos < len(data):
            length, kind = struct.unpack(">I4s", data[pos:pos + 8])
            body = data[pos + 4:pos + 8 + length]
            (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
            self.assertEqual(crc, zlib.crc32(body), kind)
            kinds.append(kind)
            pos += 12 + length
            if kind == b"IEND":
                break
        self.assertEqual(kinds, [b"IHDR", b"tEXt", b"IDAT", b"IEND"])
        self.assertEqual(self.tm.png_end(data), pos)

    def test_trailing_data_decodes_to_the_flag(self):
        data = self.m.build()
        extra = data[self.tm.png_end(data):]
        self.assertEqual(extra[:3], b"\x1f\x8b\x08")
        text = gzip.decompress(extra).decode("ascii")
        self.assertEqual(bytes.fromhex(text.splitlines()[1]).decode("ascii"), self.m.FLAG)

    def test_pixels_hold_nothing(self):
        data = self.m.build()
        start = data.index(b"IDAT") + 4
        (length,) = struct.unpack(">I", data[start - 8:start - 4])
        rows = zlib.decompress(data[start:start + length])
        stride = 1 + 3 * self.m.WIDTH
        self.assertEqual(len(rows), stride * self.m.HEIGHT)
        self.assertNotIn(b"PRACTICE", rows)

    def test_command_line_default_name(self):
        with tempfile.TemporaryDirectory() as d:
            result = run_script("make_ctf_demo.py", cwd=d)
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(os.path.join(d, "challenge.png"), "rb") as f:
                self.assertEqual(f.read(), self.m.build())
            check = run_script("trailing_bytes.py", "challenge.png", cwd=d)
            self.assertEqual(check.returncode, 1)
            self.assertIn("98 trailing bytes", check.stdout)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg and ffprobe are not installed")
class AvDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module("make_av_demo")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = cls.m.build(os.path.join(cls.tmp.name, "av_demo.mkv"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def probe(self, *args):
        result = subprocess.run(["ffprobe", "-v", "error", *args, self.path],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def ffmpeg_bytes(self, *args):
        result = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", self.path, *args],
                                capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        return result.stdout

    def test_stream_layout(self):
        out = self.probe("-show_entries", "stream=codec_type", "-of", "csv=p=0")
        self.assertEqual(out.split(), ["video", "audio", "audio", "subtitle", "attachment"])

    def test_frame_count_and_odd_frame(self):
        count = self.probe("-count_frames", "-select_streams", "v:0",
                           "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0")
        self.assertEqual(int(count), self.m.FPS * self.m.SECONDS)

        def mean(n):
            raw = self.ffmpeg_bytes("-vf", f"select=eq(n\\,{n})", "-frames:v", "1",
                                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-")
            self.assertEqual(len(raw), self.m.W * self.m.H * 3)
            return sum(raw) / len(raw)

        self.assertLess(mean(self.m.ODD_FRAME), 60)
        self.assertGreater(mean(self.m.ODD_FRAME - 1), 80)
        self.assertGreater(mean(self.m.ODD_FRAME + 1), 80)

    def test_chapter_and_comment(self):
        self.assertIn(self.m.CHAPTER_WORD, self.probe("-show_chapters", "-show_entries", "chapter_tags=title",
                                                      "-of", "csv=p=0"))
        self.assertIn("Practice file", self.probe("-show_entries", "format_tags=comment", "-of", "csv=p=0"))

    def test_subtitle_cue_and_attachment(self):
        subs = self.ffmpeg_bytes("-map", "0:s:0", "-f", "srt", "-").decode("utf-8")
        self.assertIn(self.m.SUBTITLE_WORD, subs.splitlines())
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["ffmpeg", "-v", "error", "-dump_attachment:t", "", "-i", self.path],
                           cwd=d, capture_output=True, timeout=120)
            with open(os.path.join(d, "notes.txt"), encoding="utf-8") as f:
                self.assertIn(self.m.ATTACHMENT_WORD, f.read())

    def test_second_audio_track_holds_the_keypad_digits(self):
        raw = self.ffmpeg_bytes("-map", "0:a:1", "-f", "s16le", "-ar", "8000", "-ac", "1", "-")
        samples = struct.unpack("<%dh" % (len(raw) // 2), raw)
        rate, step = 8000, 160
        low, high = (697, 770, 852, 941), (1209, 1336, 1477, 1633)
        keys = ("123A", "456B", "789C", "*0#D")

        def power(block, freq):
            k = 2 * math.cos(2 * math.pi * freq / rate)
            s1 = s2 = 0.0
            for x in block:
                s1, s2 = x + k * s1 - s2, s1
            return s1 * s1 + s2 * s2 - k * s1 * s2

        found, last = [], None
        for i in range(0, len(samples) - step, step):
            block = [v / 32768 for v in samples[i:i + step]]
            if sum(v * v for v in block) / step < 0.01:
                last = None
                continue
            key = keys[max(range(4), key=lambda j: power(block, low[j]))][
                max(range(4), key=lambda j: power(block, high[j]))]
            if key != last:
                found.append(key)
            last = key
        self.assertEqual("".join(found), self.m.DTMF_DIGITS)

    def test_missing_ffmpeg_is_a_clear_error(self):
        with unittest.mock.patch.object(self.m.shutil, "which", return_value=None):
            with self.assertRaises(RuntimeError):
                self.m.build("never_written.mkv")


@unittest.skipUnless(have_numpy_and_pillow(), "needs numpy and Pillow")
class ImageRecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = load_module("make_img_demo")
        cls.rec = load_module("imgrecipes")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.demo.build(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_demo_images_are_reproducible(self):
        with tempfile.TemporaryDirectory() as other:
            self.demo.build(other)
            for name in ("lsb_demo.png", "faint.png", "before.png", "after.png", "anim.gif"):
                with open(self.path(name), "rb") as a, open(os.path.join(other, name), "rb") as b:
                    self.assertEqual(a.read(), b.read(), name)

    def test_lsb_recipe_reads_the_message_back(self):
        from PIL import Image
        import numpy as np
        arr, names = self.rec.to_array(Image.open(self.path("lsb_demo.png")))
        data = self.rec.extract_bits(arr, names, "RGB", 1)
        self.assertTrue(data.startswith(self.demo.MESSAGE.encode("ascii") + b"\x00"))

    def test_wrong_channel_order_does_not_read_the_message(self):
        from PIL import Image
        arr, names = self.rec.to_array(Image.open(self.path("lsb_demo.png")))
        data = self.rec.extract_bits(arr, names, "BGR", 1)
        self.assertNotIn(b"Practice memo", data)

    def test_faint_text_is_nearly_invisible_until_stretched(self):
        import numpy as np
        from PIL import Image
        raw = np.asarray(Image.open(self.path("faint.png")))
        self.assertLessEqual(int(raw.max()) - int(raw.min()), 5)
        out = self.path("stretched.png")
        self.rec.cmd_stretch(argparse_ns(image=self.path("faint.png"), out=out, equalize=False))
        stretched = np.asarray(Image.open(out))
        self.assertEqual((int(stretched.min()), int(stretched.max())), (0, 255))

    def test_diff_finds_the_changed_patch(self):
        out = self.path("diff.png")
        result = run_script("imgrecipes.py", "diff", self.path("before.png"), self.path("after.png"), out,
                            cwd=self.tmp.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("160 pixels differ, largest change 2", result.stdout)
        self.assertIn("x 70 to 89, y 40 to 47", result.stdout)

    def test_diff_of_identical_images(self):
        result = run_script("imgrecipes.py", "diff", self.path("before.png"), self.path("before.png"),
                            self.path("none.png"), cwd=self.tmp.name)
        self.assertIn("identical pixels", result.stdout)

    def test_diff_rejects_different_sizes(self):
        result = run_script("imgrecipes.py", "diff", self.path("before.png"), self.path("lsb_demo.png"),
                            self.path("x.png"), cwd=self.tmp.name)
        self.assertEqual(result.returncode, 2)
        self.assertIn("differ in size", result.stderr)

    def test_frames_reports_a_repeated_frame(self):
        out = os.path.join(self.tmp.name, "frames")
        result = run_script("imgrecipes.py", "frames", self.path("anim.gif"), out, cwd=self.tmp.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("same pixels as frame 0", result.stdout)
        self.assertEqual(len(os.listdir(out)), 4)

    def test_planes_validates_bit_numbers(self):
        result = run_script("imgrecipes.py", "planes", self.path("lsb_demo.png"), "--bits", "9",
                            cwd=self.tmp.name)
        self.assertEqual(result.returncode, 2)

    def test_missing_file_is_a_clean_error(self):
        result = run_script("imgrecipes.py", "info", self.path("missing.png"), cwd=self.tmp.name)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_unknown_channel_is_a_clean_error(self):
        result = run_script("imgrecipes.py", "lsb", self.path("lsb_demo.png"), "--channels", "A",
                            cwd=self.tmp.name)
        self.assertEqual(result.returncode, 2)
        self.assertIn("no channel A", result.stderr)


@unittest.skipUnless(importlib.util.find_spec("PIL") is not None, "Pillow is not installed")
class ToolsCoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module("make_tools_cover")

    def test_png_and_bmp_are_reproducible(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.m.build(a)
            self.m.build(b)
            for name in ("cover.png", "cover.bmp", "secret.txt"):
                with open(os.path.join(a, name), "rb") as x, open(os.path.join(b, name), "rb") as y:
                    self.assertEqual(x.read(), y.read(), name)

    def test_message_is_69_bytes_and_images_are_400_by_300(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            self.m.build(d)
            with open(os.path.join(d, "secret.txt"), "rb") as handle:
                self.assertEqual(len(handle.read()), 69)
            for name in ("cover.png", "cover.bmp", "cover.jpg"):
                self.assertEqual(Image.open(os.path.join(d, name)).size, (400, 300), name)


@unittest.skipUnless(have_numpy_and_pillow(), "needs numpy and Pillow")
class LsbLabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import numpy as np
        cls.np = np
        cls.m = load_module("lsb_lab")
        cover = load_module("make_tools_cover").cover()
        cls.cover = np.asarray(cover).reshape(-1).copy()

    def test_chi_square_tail_matches_published_values(self):
        self.assertAlmostEqual(self.m.chi2_sf(18.307, 10), 0.05, places=3)
        self.assertAlmostEqual(self.m.chi2_sf(3.841, 1), 0.05, places=3)
        self.assertAlmostEqual(self.m.chi2_sf(124.342, 100), 0.05, places=3)
        self.assertEqual(self.m.chi2_sf(0, 5), 1.0)

    def test_capacity(self):
        self.assertEqual(self.m.capacity_bytes(360000), 44996)
        self.assertEqual(self.m.capacity_bytes(16), 0)

    def test_round_trip_in_every_mode_and_method(self):
        msg = b"Practice note: meet at the pier."
        for mode in ("sequential", "keyed"):
            for method in ("replace", "match"):
                out = self.m.embed_message(self.cover, msg, mode, method, key=7)
                self.assertEqual(self.m.extract_message(out, mode, key=7), msg, (mode, method))

    def test_replace_changes_only_the_lowest_bit(self):
        out = self.m.embed_message(self.cover, b"x" * 500, "sequential", "replace")
        self.assertTrue(((out ^ self.cover) <= 1).all())

    def test_matching_changes_by_at_most_one_and_stays_in_range(self):
        values = self.np.array([0, 255] * 200, dtype=self.np.uint8)
        out = self.m.embed_message(values, b"\x55" * 30, "keyed", "match", key=3)
        self.assertTrue((self.np.abs(out.astype(int) - values.astype(int)) <= 1).all())
        self.assertEqual(self.m.extract_message(out, "keyed", key=3), b"\x55" * 30)

    def test_sequential_touches_only_the_prefix(self):
        out = self.m.embed_message(self.cover, b"hi", "sequential", "replace")
        self.assertTrue((out[48:] == self.cover[48:]).all())

    def test_wrong_key_does_not_read_the_message(self):
        out = self.m.embed_message(self.cover, b"secret practice text", "keyed", "replace", key=1)
        with self.assertRaises(ValueError):
            self.m.extract_message(out, "keyed", key=2)

    def test_too_long_message_is_refused(self):
        with self.assertRaises(ValueError):
            self.m.embed_message(self.cover, b"x" * 45000, "sequential", "replace")

    def test_full_replacement_scores_near_one_and_clean_cover_does_not(self):
        clean = self.m.pairs_test(self.cover)[0]
        rng = self.np.random.default_rng(0)
        msg = bytes(rng.integers(0, 256, self.m.capacity_bytes(len(self.cover)), dtype=self.np.uint8))
        full = self.m.pairs_test(self.m.embed_message(self.cover, msg, "sequential", "replace"))[0]
        self.assertLess(clean, 0.01)
        self.assertGreater(full, 0.99)

    def test_matching_evades_the_whole_picture_pair_test(self):
        rng = self.np.random.default_rng(0)
        msg = bytes(rng.integers(0, 256, self.m.capacity_bytes(len(self.cover)), dtype=self.np.uint8))
        out = self.m.embed_message(self.cover, msg, "keyed", "match", key=1)
        self.assertLess(self.m.pairs_test(out)[0], 0.5)

    def test_window_scan_finds_a_half_filled_picture(self):
        rng = self.np.random.default_rng(0)
        msg = bytes(rng.integers(0, 256, self.m.capacity_bytes(len(self.cover)) // 2, dtype=self.np.uint8))
        out = self.m.embed_message(self.cover, msg, "sequential", "replace")
        scores = [score for _, score in self.m.window_scan(out, 30000)]
        self.assertTrue(all(score > 0.99 for score in scores[:5]))
        clean = [score for _, score in self.m.window_scan(self.cover, 30000)]
        self.assertTrue(all(score < 0.99 for score in clean))

    def test_cli_round_trip_and_clean_errors(self):
        with tempfile.TemporaryDirectory() as d:
            from PIL import Image
            Image.fromarray(self.cover.reshape(300, 400, 3)).save(os.path.join(d, "c.png"))
            r = run_script("lsb_lab.py", "embed", "c.png", "hello there", "s.png", "--mode", "keyed", "--key", "4", cwd=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = run_script("lsb_lab.py", "extract", "s.png", "--mode", "keyed", "--key", "4", cwd=d)
            self.assertEqual(r.stdout.strip(), "hello there")
            r = run_script("lsb_lab.py", "extract", "s.png", "--mode", "keyed", "--key", "5", cwd=d)
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("Traceback", r.stderr)
            r = run_script("lsb_lab.py", "embed", "c.png", "x", "out.jpg", cwd=d)
            self.assertEqual(r.returncode, 2)
            r = run_script("lsb_lab.py", "detect", "missing.png", cwd=d)
            self.assertEqual(r.returncode, 2)


class PngChunkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = load_module("make_png_demo")
        cls.tool = load_module("pngchunks")
        cls.data = cls.demo.build()

    def run_tool(self, data, *args):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "t.png"), "wb") as handle:
                handle.write(data)
            return run_script("pngchunks.py", "t.png", *args, cwd=d)

    def test_demo_is_reproducible(self):
        self.assertEqual(self.demo.build(), self.demo.build())

    def test_demo_chunk_order_and_crcs(self):
        chunks, end = self.tool.parse(self.data)
        self.assertEqual([c["type"] for c in chunks],
                         ["IHDR", "gAMA", "sRGB", "pHYs", "tIME", "tEXt", "zTXt", "iTXt", "IDAT", "IEND"])
        self.assertTrue(all(c["crc_ok"] for c in chunks))
        self.assertEqual(end, len(self.data))
        self.assertEqual(self.tool.check_order(chunks), [])

    def test_iend_crc_is_the_well_known_constant(self):
        self.assertEqual(zlib.crc32(b"IEND") & 0xFFFFFFFF, 0xAE426082)
        self.assertTrue(self.data.endswith(bytes.fromhex("0000000049454e44ae426082")))

    def test_descriptions_decode_the_standard_chunks(self):
        chunks, _ = self.tool.parse(self.data)
        text = {c["type"]: self.tool.describe(c) for c in chunks}
        self.assertEqual(text["IHDR"], "64 x 40, 8-bit RGB, not interlaced")
        self.assertEqual(text["pHYs"], "2835 x 2835 per metre")
        self.assertEqual(text["tIME"], "2026-12-16 09:30:00")
        self.assertEqual(text["tEXt"], "Title = Chunk demo")
        self.assertIn("Compressed text lives here.", text["zTXt"])
        self.assertIn("Venatus practice file", text["iTXt"])

    def test_filter_counts_for_the_demo(self):
        chunks, _ = self.tool.parse(self.data)
        self.assertEqual(self.tool.filter_counts(chunks), [8, 8, 8, 8, 8])

    def test_pixels_decode_with_pillow(self):
        import io
        try:
            from PIL import Image
            import numpy as np
        except ImportError:
            self.skipTest("Pillow and numpy are not installed")
        arr = np.asarray(Image.open(io.BytesIO(self.data)).convert("RGB"))
        expected = np.frombuffer(b"".join(self.demo.pixel_rows()), dtype=np.uint8).reshape(40, 64, 3)
        self.assertTrue((arr == expected).all())

    def test_a_flipped_byte_is_reported_as_a_bad_crc(self):
        broken = bytearray(self.data)
        broken[33 + 8] ^= 1
        r = self.run_tool(bytes(broken), "--quiet")
        self.assertEqual(r.returncode, 1)
        self.assertIn("gAMA", r.stdout)
        self.assertIn("CRC BAD", r.stdout)

    def test_truncation_is_reported(self):
        r = self.run_tool(self.data[:-40], "--quiet")
        self.assertEqual(r.returncode, 1)
        self.assertIn("past the end of the file", r.stdout)
        self.assertIn("no IEND", r.stdout)

    def test_trailing_bytes_are_reported_but_are_not_an_error(self):
        r = self.run_tool(self.data + b"EXTRA", "--quiet")
        self.assertEqual(r.returncode, 0)
        self.assertIn("5 bytes starting at offset", r.stdout)

    def test_wrong_signature_is_a_clean_error(self):
        r = self.run_tool(b"\x89PNX\r\n\x1a\n" + self.data[8:])
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_missing_file_is_a_clean_error(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_script("pngchunks.py", "nothing.png", cwd=d)
        self.assertEqual(r.returncode, 2)

    def test_order_problems_are_found(self):
        chunks, _ = self.tool.parse(self.data)
        swapped = [chunks[1], chunks[0]] + chunks[2:]
        self.assertIn("the first chunk is not IHDR", self.tool.check_order(swapped))
        no_end = [c for c in chunks if c["type"] != "IEND"]
        self.assertIn("no IEND chunk", self.tool.check_order(no_end))

    def test_unknown_names_are_labelled_as_unknown_to_the_tool(self):
        chunk = {"type": "xxXx", "data": b"", "length": 0}
        self.assertIn("not in the list", self.tool.describe(chunk))

    def test_inflate_limit_stops_a_decompression_bomb(self):
        bomb = zlib.compress(b"\x00" * (2 * 1024 * 1024))
        old = self.tool.MAX_INFLATE
        self.tool.MAX_INFLATE = 1024
        try:
            with self.assertRaises(self.tool.PngError):
                self.tool.inflate(bomb)
        finally:
            self.tool.MAX_INFLATE = old


class GifDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = load_module("make_gif_demo")
        cls.tool = load_module("gifscan")
        cls.data = cls.demo.build()
        cls.info = cls.tool.parse(cls.data)

    def run_tool(self, data, *args):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "t.gif"), "wb") as handle:
                handle.write(data)
            return run_script("gifscan.py", "t.gif", *args, cwd=d)

    def test_demo_is_reproducible(self):
        self.assertEqual(self.demo.build(), self.demo.build())

    def test_structure(self):
        self.assertEqual(self.info["version"], "89a")
        self.assertEqual((self.info["width"], self.info["height"]), (16, 16))
        self.assertEqual(len(self.info["frames"]), 32)
        self.assertEqual(len(self.info["global_palette"]), 48)
        self.assertTrue(all(f["complete"] for f in self.info["frames"]))

    def test_every_frame_decodes_to_the_expected_pixels(self):
        for n, frame in enumerate(self.info["frames"]):
            self.assertEqual(list(frame["pixels"]), self.demo.frame_pixels(n), n)

    def test_pillow_agrees_with_the_hand_written_file(self):
        try:
            from PIL import Image, ImageSequence
        except ImportError:
            self.skipTest("Pillow is not installed")
        import io
        im = Image.open(io.BytesIO(self.data))
        self.assertEqual(im.n_frames, 32)
        for n, frame in enumerate(ImageSequence.Iterator(im)):
            rgb = frame.convert("RGB")
            got = [rgb.getpixel((x, y)) for y in range(16) for x in range(16)]
            self.assertEqual(got, [self.demo.USED[v] for v in self.demo.frame_pixels(n)], n)

    def test_unused_palette_entries_hold_the_first_word(self):
        unused = dict(self.tool.unused_entries(self.info))
        raw = b"".join(bytes(unused[i]) for i in (4, 5, 6))
        self.assertTrue(raw.startswith(self.demo.WORD_PALETTE))
        self.assertTrue(all(i not in unused for i in range(4)))

    def test_delay_low_bits_spell_the_second_word(self):
        bits = "".join(str(f["delay"] & 1) for f in self.info["frames"])
        raw = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
        self.assertEqual(raw, self.demo.WORD_DELAYS)
        self.assertEqual({f["delay"] for f in self.info["frames"]}, {10, 11})

    def test_comment_and_trailer(self):
        comments = [text for kind, text in self.info["events"] if kind == "comment"]
        self.assertEqual(comments, [self.demo.WORD_COMMENT])
        self.assertEqual(self.info["trailing"], self.demo.WORD_TRAILER)
        self.assertEqual(self.data[self.info["trailer_offset"]], 0x3B)

    def test_lzw_round_trip_with_code_size_growth(self):
        import random
        rng = random.Random(1)
        for n, top in ((20000, 16), (5000, 4), (100000, 16)):
            pixels = [rng.randrange(top) for _ in range(n)]
            encoded = self.demo.lzw_encode(pixels, 4)
            self.assertEqual(list(self.tool.lzw_decode(encoded, 4, n)), pixels)

    def test_cli_output_names_all_four_places(self):
        r = self.run_tool(self.data, "--delays")
        self.assertEqual(r.returncode, 0, r.stderr)
        for needle in ("LAN", "SPARROW", "read as bytes: PIER", "after the trailer: 10 bytes", "TAIL:HERON"):
            self.assertIn(needle, r.stdout)

    def test_truncated_file_is_a_clean_error(self):
        r = self.run_tool(self.data[:500])
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_wrong_header_is_a_clean_error(self):
        r = self.run_tool(b"PNG not a gif at all" + b"\x00" * 20)
        self.assertEqual(r.returncode, 2)

    def test_missing_trailer_is_reported(self):
        cut = self.data[:self.info["trailer_offset"]]
        r = self.run_tool(cut)
        self.assertEqual(r.returncode, 0)
        self.assertIn("no GIF trailer", r.stdout)

    def test_unknown_block_type_is_an_error(self):
        broken = bytearray(self.data)
        broken[13 + 48] = 0x99
        r = self.run_tool(bytes(broken))
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown block type", r.stderr)

    def test_missing_file_is_a_clean_error(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_script("gifscan.py", "nothing.gif", cwd=d)
        self.assertEqual(r.returncode, 2)


class WavLsbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_module("wavlsb")
        cls.demo = load_module("make_wav_demo")
        cls.samples = cls.demo.samples()

    def test_demo_shape_and_silence(self):
        rate = self.demo.RATE
        self.assertEqual(len(self.samples), 6 * rate)
        self.assertTrue(all(v == 0 for v in self.samples[int(1.5 * rate):int(2.5 * rate)]))

    def test_round_trip_every_depth_and_mode(self):
        for bits in (1, 2, 3, 4):
            for mode in ("sequential", "keyed"):
                out = self.tool.embed(self.samples, b"practice", bits, mode, 7)
                self.assertEqual(self.tool.extract(out, bits, mode, 7), b"practice")
                changed, largest, _ = self.tool.compare(self.samples, out)
                self.assertGreater(changed, 0)
                self.assertLess(largest, 2 ** bits)

    def test_capacity_limit(self):
        small = self.samples[:80]
        self.assertEqual(self.tool.capacity(len(small), 1), 6)
        self.tool.embed(small, b"123456")
        with self.assertRaises(ValueError):
            self.tool.embed(small, b"1234567")

    def test_clean_file_is_rejected(self):
        with self.assertRaises(ValueError):
            self.tool.extract(self.samples)

    def test_silence_shows_the_marks(self):
        rate = self.demo.RATE
        out = self.tool.embed(self.samples, b"x" * 20000)
        clean = self.tool.window_stats(self.samples, rate // 2)
        dirty = self.tool.window_stats(out, rate // 2)
        self.assertEqual(clean[3][1], 0)
        self.assertEqual(dirty[3][1], 1)
        self.assertGreater(dirty[3][2], 0.2)
        self.assertEqual(dirty[9][1], 0)

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            self.demo.build(os.path.join(d, "in.wav"))
            result = run_script("wavlsb.py", "embed", "in.wav", "out.wav", "hello there", cwd=d)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(run_script("wavlsb.py", "extract", "out.wav", cwd=d).stdout.strip(), "hello there")
            self.assertEqual(run_script("wavlsb.py", "extract", "in.wav", cwd=d).returncode, 1)


class JpegMetaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.demo = load_module("make_meta_demo")
        except ImportError:
            raise unittest.SkipTest("Pillow is not installed")
        cls.tool = load_module("jpegmeta")
        cls.data = cls.demo.build()

    def test_demo_is_reproducible(self):
        self.assertEqual(self.demo.build(), self.data)

    def test_every_note_is_found(self):
        rows, thumbnail, trailing = self.tool.inspect(self.data)
        text = "\n".join(v for r in rows for v in r["values"])
        for note in (self.demo.NOTE_EXIF, self.demo.NOTE_XMP, self.demo.NOTE_IPTC, self.demo.KEYWORD_IPTC,
                     self.demo.NOTE_ICC, self.demo.NOTE_COM):
            self.assertIn(note, text)
        self.assertEqual(trailing, 0)
        self.assertEqual(thumbnail[:2], b"\xff\xd8")

    def test_icc_note_is_not_plain_ascii(self):
        self.assertNotIn(self.demo.NOTE_ICC.encode(), self.data)
        self.assertIn(self.demo.NOTE_ICC.encode("utf-16-be"), self.data)

    def test_trailing_bytes_and_bad_input(self):
        self.assertEqual(self.tool.inspect(self.data + b"extra")[2], 5)
        with self.assertRaises(ValueError):
            self.tool.inspect(b"not a jpeg")
        with self.assertRaises(ValueError):
            self.tool.inspect(self.data[:30])

    def test_command_line_saves_thumbnail(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "m.jpg"), "wb") as handle:
                handle.write(self.data)
            result = run_script("jpegmeta.py", "m.jpg", "--thumbnail", "t.jpg", cwd=d)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(os.path.exists(os.path.join(d, "t.jpg")))


class DnsScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = load_module("make_dns_demo")
        cls.tool = load_module("dnsscan")
        cls.data = cls.demo.build()
        cls.rows = cls.tool.read_queries(cls.data)
        cls.summary = {r["domain"]: r for r in cls.tool.summarise(cls.rows)}

    def test_demo_is_reproducible(self):
        self.assertEqual(self.demo.build(), self.data)
        self.assertEqual(len(self.rows), 379)

    def test_tunnel_names_are_valid_and_reversible(self):
        import base64
        names = self.demo.tunnel_names(self.demo.secret_text())
        self.assertTrue(all(len(part) <= 63 for n in names for part in n.split(".")))
        text = "".join(n.split(".")[1] for n in names).upper()
        text += "=" * (-len(text) % 8)
        self.assertEqual(zlib.decompress(base64.b32decode(text)), self.demo.secret_text())

    def test_measurements(self):
        tunnel, cdn = self.summary["sync-status.example"], self.summary["fastcdn.example"]
        self.assertEqual((tunnel["queries"], tunnel["unique"], tunnel["types"]["TXT"]), (19, 19, 19))
        self.assertEqual(self.tool.flags(tunnel, 20, 30, 3.5), ["long", "random-looking"])
        self.assertEqual(self.tool.flags(cdn, 20, 30, 3.5), ["many-names", "long", "random-looking"])
        self.assertIn("mostly-TXT/NULL", self.tool.flags(tunnel, 15, 30, 3.5))
        self.assertEqual(self.tool.flags(self.summary["shop.example"], 20, 30, 3.5), [])

    def test_bad_input(self):
        for bad in (b"", b"\x0a\x0d\x0d\x0a" + bytes(40), self.data[:60]):
            with self.assertRaises(ValueError):
                self.tool.read_queries(bad)


class RepairFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.demo = load_module("make_broken_demo")
        except ImportError:
            raise unittest.SkipTest("Pillow is not installed")
        cls.tool = load_module("repairfile")
        cls.files = cls.demo.build()

    def test_png_signature_and_size(self):
        for name in ("nosig.png", "wrongsize.png"):
            fixed, notes = self.tool.fix_png(self.files[name])
            self.assertEqual(fixed, self.files["scene.png"], name)
            self.assertEqual(len(notes), 1)

    def test_png_rows(self):
        fixed, rows, height = self.tool.salvage_rows(self.files["cut.png"])
        self.assertEqual(height, 200)
        self.assertTrue(0 < rows < 200)
        self.assertEqual(self.tool.fix_png(fixed)[1], [])

    def test_jpeg_start(self):
        fixed, start = self.tool.fix_jpeg(self.files["nohead.jpg"])
        self.assertEqual((fixed, start), (self.files["scene.jpg"], 20))
        with self.assertRaises(ValueError):
            self.tool.fix_jpeg(self.files["scene.jpg"])

    def test_jpeg_picks_the_picture_not_the_thumbnail(self):
        from PIL import Image
        good = load_module("make_meta_demo").build()
        fixed, _ = self.tool.fix_jpeg(bytes(20) + good[20:])
        self.assertEqual(Image.open(io.BytesIO(fixed)).size, (400, 300))
        with self.assertRaises(ValueError):
            self.tool.fix_jpeg(good)

    def test_jpeg_rgb_colours_survive(self):
        from PIL import Image
        out = io.BytesIO()
        Image.open(io.BytesIO(self.files["scene.png"])).save(out, "JPEG", keep_rgb=True, quality=90)
        good = out.getvalue()
        # 18 bytes: the start marker and the Adobe segment, but not the first table
        fixed, _ = self.tool.fix_jpeg(bytes(18) + good[18:])
        self.assertEqual(Image.open(io.BytesIO(fixed)).tobytes(), Image.open(io.BytesIO(good)).tobytes())

    def test_jpeg_refuses_when_a_needed_table_is_gone(self):
        with self.assertRaises(ValueError):
            self.tool.fix_jpeg(bytes(40) + self.files["scene.jpg"][40:])

    def test_zip_stored_entry_with_late_size_is_not_saved_empty(self):
        class Pipe(io.RawIOBase):
            def __init__(self):
                self.data = bytearray()

            def writable(self):
                return True

            def write(self, chunk):
                self.data += chunk
                return len(chunk)

        pipe = Pipe()
        with zipfile.ZipFile(pipe, "w") as z:
            z.writestr(zipfile.ZipInfo("stored.txt"), b"hello", compress_type=zipfile.ZIP_STORED)
            z.writestr(zipfile.ZipInfo("packed.txt"), b"hello " * 20, compress_type=zipfile.ZIP_DEFLATED)
        found = {n: c for _, n, c, _ in self.tool.zip_entries(bytes(pipe.data))}
        self.assertIsNone(found["stored.txt"])
        self.assertEqual(found["packed.txt"], b"hello " * 20)

    def test_zip_without_directory(self):
        found = {n: c for _, n, c, _ in self.tool.zip_entries(self.files["nodir.zip"])}
        self.assertEqual(found, {n: t.encode() for n, t in self.demo.FILES})

    def test_zip_damaged_signature(self):
        data, restored = self.tool.fix_local_signatures(self.files["badsig.zip"])
        self.assertEqual(restored, [0])
        self.assertEqual(data, self.files["notes.zip"])

    def test_unsafe_names_are_refused(self):
        for name in ("../up.txt", "a/../../b", "C:/x", "", "..\\up"):
            self.assertIsNone(self.tool.safe_path("out", name), name)
        self.assertEqual(self.tool.safe_path("out", "/abs/x"), os.path.join("out", "abs", "x"))

    def test_command_line_refuses_to_overwrite_input(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a.png"), "wb") as handle:
                handle.write(self.files["nosig.png"])
            self.assertEqual(run_script("repairfile.py", "png", "a.png", "a.png", cwd=d).returncode, 2)
            self.assertEqual(run_script("repairfile.py", "png", "a.png", "b.png", cwd=d).returncode, 0)


def argparse_ns(**kwargs):
    import argparse
    return argparse.Namespace(**kwargs)


def mp3_frame(lengths=(0, 0), private=0):
    """One silent MPEG-1 Layer III mono frame at 128 kbit/s with the given part2_3_length values."""
    side = 0
    for i, value in enumerate(lengths):
        side |= value << (17 * 8 - (9 + 5 + 4) - i * 59 - 12)
    header = bytes([0xFF, 0xFB, 0x90 | private, 0xC0])
    return (header + side.to_bytes(17, "big")).ljust(417, b"\x00")


class Mp3FramesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_module("mp3frames")

    def test_frames_side_info_and_private_bits(self):
        word = "Hi"
        bits = [ord(c) >> (7 - i) & 1 for c in word for i in range(8)]
        data = b"".join(mp3_frame((1000 + n, 2001), bit) for n, bit in enumerate(bits))
        parsed = self.tool.parse(data)
        self.assertEqual(len(parsed["frames"]), 16)
        self.assertEqual(parsed["gaps"], [])
        self.assertEqual(self.tool.audio_lengths(data, parsed)[:4], [1000, 2001, 1001, 2001])
        self.assertEqual(self.tool.header_bits(data, parsed["frames"], "private")[1], b"Hi")

    def test_tags_padding_and_appended_bytes(self):
        body = b"TIT2" + (4).to_bytes(4, "big") + b"\x00\x00\x00abc" + b"\x00" * 8 + b"hidden" + b"\x00" * 4
        tag = b"ID3\x03\x00\x00" + bytes([0, 0, 0, len(body)]) + body
        v1 = b"TAG" + b"name".ljust(125, b"\x00")
        data = tag + mp3_frame() * 3 + b"tail words" + v1
        parsed = self.tool.parse(data)
        self.assertEqual(parsed["tags"][0]["frames"], [("TIT2", b"\x00abc")])
        self.assertIn(b"hidden", parsed["tags"][0]["padding"])
        self.assertEqual(len(parsed["frames"]), 3)
        self.assertEqual([data[a:b] for a, b in parsed["gaps"]], [b"tail words"])
        self.assertIsNotNone(parsed["id3v1"])
        lines = []
        self.tool.report(data, parsed, lines.append)
        self.assertIn("NOT all zero: ", "\n".join(lines))

    def test_junk_input_does_not_crash(self):
        import random
        for junk in (b"", b"ID3", b"\xff\xfb", random.Random(5).randbytes(20000), mp3_frame()[:100]):
            self.tool.report(junk, self.tool.parse(junk), lambda line: None)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")
    def test_practice_file(self):
        demo = load_module("make_mp3_demo")
        try:
            data = demo.build()
        except subprocess.CalledProcessError:
            self.skipTest("this ffmpeg build has no libmp3lame")
        parsed = self.tool.parse(data)
        tag = parsed["tags"][0]
        notes = {name: self.tool.describe_frame(name, body) for name, body in tag["frames"]}
        self.assertEqual(notes["COMM"], demo.NOTE_COMMENT)
        self.assertIn(demo.NOTE_CUSTOM, notes["TXXX"])
        self.assertIn(demo.NOTE_PADDING.encode(), tag["padding"])
        _, packed = self.tool.header_bits(data, parsed["frames"], "private")
        self.assertEqual(packed.rstrip(b"\x00"), demo.NOTE_PRIVATE.encode())
        self.assertEqual([data[a:b] for a, b in parsed["gaps"]], [demo.NOTE_TAIL.encode()])
        self.assertIn(demo.NOTE_V1.encode(), parsed["id3v1"])


if __name__ == "__main__":
    unittest.main()
