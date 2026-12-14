import base64
import gzip
import os
import struct
import zlib
import tempfile
import unittest
import zipfile

from hci_analyzer.application.export_records import ExportColumn, ExportRecords, ExportScope
from hci_analyzer.application.get_detail import GetRecordDetail
from hci_analyzer.application.open_capture import OpenCapture
from hci_analyzer.application.query_records import QueryRecords
from hci_analyzer.domain.services.query_parser import parse_query
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from hci_analyzer.infrastructure.export.csv_exporter import CsvExporter
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hci_folder_")
        base = year0_us(1_767_000_000.0)
        handle = 0x40
        # A: connection + 3 notifications at +1/+2/+3 ms
        a = BtsnoopBuilder()
        a.le_connection_complete(base, handle, "AA:BB:CC:DD:EE:FF")
        for k in (1, 2, 3):
            a.att(base + k * 1000, handle, 4, 0x1B,
                  struct.pack("<H", 0x12) + bytes([k]), direction_tx=False)
        # B: rotated overlap at +2/+3, plus a new one at +4
        b = BtsnoopBuilder()
        for k in (2, 3, 4):
            b.att(base + k * 1000, handle, 4, 0x1B,
                  struct.pack("<H", 0x12) + bytes([k]), direction_tx=False)
        self.path_a = os.path.join(self.dir, "btsnoop_hci.log")
        self.path_b = os.path.join(self.dir, "btsnoop_hci.log.last")
        a.write(self.path_a)
        b.write(self.path_b)
        self.repo = BtsnoopCaptureRepository()

    def tearDown(self):
        self.repo.close()
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def test_merge_and_dedupe(self):
        capture = self.repo.open(self.dir)
        self.assertEqual(capture.record_count, 5)  # 4 + 3 - 2 overlaps
        self.assertTrue(any("deduplicated 2" in note for note in capture.notes))
        times = [capture.index.timestamps_ns[i] for i in range(capture.record_count)]
        self.assertEqual(times, sorted(times))

    def test_detail_and_export_across_sources(self):
        session = OpenCapture(self.repo).execute(self.dir).session
        page = QueryRecords(session).execute(parse_query("att_handle:0x12"), page_size=10)
        self.assertEqual(page.total, 4)
        # Last notification comes from the .last file; detail must read it back.
        detail = GetRecordDetail().execute(session, page.rows[-1].index)
        self.assertIn("Handle Value Notification", detail.summary)
        out = os.path.join(self.dir, "out.csv")
        try:
            report = ExportRecords(CsvExporter()).execute(
                session, ExportScope.FILTERED, out,
                columns=(ExportColumn.INDEX, ExportColumn.SUMMARY),
                query=parse_query("att_handle:0x12"))
            self.assertEqual(report.rows, 4)
        finally:
            if os.path.exists(out):
                os.remove(out)

    def test_zip_bugreport_member(self):
        zip_path = os.path.join(self.dir, "bugreport.zip")
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.write(self.path_a, "FS/data/misc/bluetooth/logs/btsnoop_hci.log")
        capture = self.repo.open(zip_path)
        self.assertEqual(capture.record_count, 4)
        self.assertTrue(any("zip bugreport.zip" in note for note in capture.notes))

    def test_identical_files_are_skipped(self):
        copy = os.path.join(self.dir, "copy.log")
        with open(self.path_a, "rb") as source, open(copy, "wb") as dest:
            dest.write(source.read())
        capture = self.repo.open(self.dir)
        self.assertEqual(capture.record_count, 5)  # a + b merged; copy skipped
        self.assertTrue(any("duplicate file content" in note
                            for note in capture.notes))

    def test_gz_member(self):
        other = tempfile.mkdtemp(prefix="hci_gz_")
        try:
            gz_path = os.path.join(other, "btsnoop_hci.log.gz")
            with open(self.path_a, "rb") as source, gzip.open(gz_path, "wb") as dest:
                dest.write(source.read())
            capture = self.repo.open(other)
            self.assertEqual(capture.record_count, 4)
            self.assertTrue(any("gz" in note for note in capture.notes))
        finally:
            for name in os.listdir(other):
                os.remove(os.path.join(other, name))
            os.rmdir(other)

    def test_bugreport_txt_inside_zip(self):
        # btsnooz blob wrapped in the bugreport text markers.
        records = bytes([0x0E, 0x04, 1, 0x03, 0x0C, 0])
        body = struct.pack("<HIb", len(records) + 1, 0, 0x10) + records
        blob = bytes([1]) + struct.pack("<Q", 1_767_000_000_000_000) \
            + zlib.compress(body)
        text = ("--- BEGIN:BTSNOOP_LOG_SUMMARY\n"
                + base64.b64encode(blob).decode("ascii")
                + "\n--- END:BTSNOOP_LOG_SUMMARY\n")
        zip_path = os.path.join(self.dir, "bugreport-text.zip")
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr("bugreport-2026-12-15.txt", text)
        capture = self.repo.open(zip_path)
        self.assertEqual(capture.record_count, 1)
        self.assertIn("Command Complete", capture.index.summary_at(0))

    def test_no_capture_files(self):
        empty = tempfile.mkdtemp(prefix="hci_empty_")
        try:
            with open(os.path.join(empty, "readme.txt"), "w") as handle:
                handle.write("nothing here")
            with self.assertRaises(Exception):
                self.repo.open(empty)
        finally:
            for name in os.listdir(empty):
                os.remove(os.path.join(empty, name))
            os.rmdir(empty)


if __name__ == "__main__":
    unittest.main()
