import os
import struct
import tempfile
import unittest

from hci_analyzer.application.export_records import ExportColumn, ExportRecords, ExportScope
from hci_analyzer.application.get_detail import GetRecordDetail
from hci_analyzer.application.open_capture import OpenCapture
from hci_analyzer.application.query_records import QueryRecords
from hci_analyzer.domain.services.query_parser import parse_query
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from hci_analyzer.infrastructure.export.csv_exporter import CsvExporter
from hci_analyzer.infrastructure.index.disk_index import MmapRecordIndex
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


class DiskIndexTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hci_disk_")
        base = year0_us(1_767_000_000.0)
        b = BtsnoopBuilder()
        b.le_connection_complete(base, 0x40, "AA:BB:CC:DD:EE:FF")
        att = (bytes([7]) + struct.pack("<H", 0x11) + b"\x12"
               + struct.pack("<H", 0x14) + struct.pack("<H", 0x2A4D))
        b.att(base + 1000, 0x40, 4, 0x09, att)
        for k in range(5):
            b.att(base + (2 + k) * 1000, 0x40, 4, 0x1B,
                  struct.pack("<H", 0x14) + bytes([1, k]), direction_tx=False)
        self.path = os.path.join(self.dir, "demo.log")
        b.write(self.path)
        self.repo = BtsnoopCaptureRepository()
        self.repo.index_mode = "disk"

    def tearDown(self):
        self.repo.close()
        for name in os.listdir(self.dir):
            path = os.path.join(self.dir, name)
            if os.path.isfile(path):
                os.remove(path)
        os.rmdir(self.dir)

    def test_open_query_detail_export(self):
        session = OpenCapture(self.repo).execute(self.path).session
        self.assertIsInstance(session.capture.index, MmapRecordIndex)
        text_page = QueryRecords(session).execute(
            parse_query("notification"), page_size=10)
        self.assertEqual(text_page.total, 5)
        page = QueryRecords(session).execute(parse_query("uuid:2a4d"), page_size=2)
        self.assertEqual(page.total, 6)  # declaration + 5 inherited notifications
        self.assertEqual(page.rows[0].att_handle, "0x0011")
        detail = GetRecordDetail().execute(session, page.rows[0].index)
        self.assertIn("Read By Type Response", detail.summary)
        out = os.path.join(self.dir, "out.csv")
        report = ExportRecords(CsvExporter()).execute(
            session, ExportScope.FILTERED, out,
            columns=(ExportColumn.INDEX, ExportColumn.ATT_HANDLE,
                     ExportColumn.DELTA_PREV_GROUP_MS),
            query=parse_query("att_handle:0x0014"))
        self.assertEqual(report.rows, 5)
        with open(out, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertTrue(lines[1].endswith(","))
        self.assertTrue(lines[2].endswith("1.000"))

    def test_folder_disk_mode(self):
        folder = tempfile.mkdtemp(prefix="hci_disk_folder_")
        try:
            b = BtsnoopBuilder()
            base = year0_us(1_767_000_000.0)
            for i in range(3):
                b.command(base + i * 1000, 0x200A, b"\x01")
            b.write(os.path.join(folder, "btsnoop_hci.log"))
            session = OpenCapture(self.repo).execute(folder).session
            self.assertIsInstance(session.capture.index, MmapRecordIndex)
            self.assertEqual(session.capture.record_count, 3)
            page = QueryRecords(session).execute(parse_query("opcode:0x200a"))
            self.assertEqual(page.total, 3)
        finally:
            for name in os.listdir(folder):
                os.remove(os.path.join(folder, name))
            os.rmdir(folder)

    def test_empty_capture_disk(self):
        empty = os.path.join(self.dir, "empty.log")
        with open(empty, "wb") as handle:
            handle.write(b"btsnoop\x00" + struct.pack(">II", 1, 1002))
        session = OpenCapture(self.repo).execute(empty).session
        self.assertEqual(session.capture.record_count, 0)
        page = QueryRecords(session).execute(parse_query(""))
        self.assertEqual(page.total, 0)


if __name__ == "__main__":
    unittest.main()
