import csv
import os
import struct
import tempfile
import unittest

from hci_analyzer.application.export_records import (
    ExportColumn, ExportRecords, ExportScope,
)
from hci_analyzer.application.get_detail import GetRecordDetail
from hci_analyzer.application.open_capture import OpenCapture
from hci_analyzer.application.query_records import QueryRecords
from hci_analyzer.domain.services.query_parser import parse_query
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from hci_analyzer.infrastructure.export.csv_exporter import CsvExporter
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        builder = BtsnoopBuilder()
        base = year0_us(1_767_000_000.0)
        builder.le_connection_complete(base, 0x40, "AA:BB:CC:DD:EE:FF")
        builder.command(base + 100, 0x200A, b"\x01")
        builder.command_complete(base + 200, 0x200A)
        long_value = bytes(range(40))
        builder.att(base + 300, 0x40, 0x0004, 0x12,
                    struct.pack("<H", 0x12) + long_value)
        builder.disconnection_complete(base + 400, 0x40)
        fd, self.path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(builder.to_bytes())
        self.repo = BtsnoopCaptureRepository()
        self.result = OpenCapture(self.repo).execute(self.path)
        self.session = self.result.session

    def tearDown(self):
        self.repo.close()
        os.remove(self.path)

    def test_open_and_query(self):
        self.assertEqual(self.session.capture.record_count, 6)
        page = QueryRecords(self.session).execute(parse_query("att"))
        self.assertEqual(page.total, 1)
        self.assertEqual(page.rows[0].handle, "0x0040")

    def test_detail_reassembles_long_write(self):
        detail = GetRecordDetail().execute(self.session, 3)
        self.assertIn("Write Request", detail.summary)
        self.assertEqual(detail.decoded.fragment_start, 3)
        self.assertEqual(detail.decoded.fragment_end, 4)
        self.assertIn("reassembled", " ".join(detail.notes))
        self.assertIn("ATT Write Request", detail.decoded.text())

    def test_export_filtered(self):
        out = self.path + ".csv"
        try:
            report = ExportRecords(CsvExporter()).execute(
                self.session, ExportScope.FILTERED, out,
                columns=(ExportColumn.INDEX, ExportColumn.SUMMARY),
                query=parse_query("att"))
            self.assertEqual(report.rows, 1)
            with open(out, "r", encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[0], ["record", "summary"])
            self.assertIn("Write Request", rows[1][1])
        finally:
            if os.path.exists(out):
                os.remove(out)

    def test_h1_capture(self):
        builder = BtsnoopBuilder(datalink=1001)
        base = year0_us(1_767_000_000.0)
        # H1 records have no type byte; flags say command/event/ACL.
        builder.raw_record(base, b"\x03\x0c\x00", flags=0x02)
        att = b"\x52" + struct.pack("<H", 0x12) + b"\xaa"
        l2 = struct.pack("<HH", len(att), 4) + att
        acl = struct.pack("<HH", 0x40 | (0b00 << 12), len(l2)) + l2
        builder.raw_record(base + 1000, acl, flags=0x00)
        fd, path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(builder.to_bytes())
        repo = BtsnoopCaptureRepository()
        try:
            session = OpenCapture(repo).execute(path).session
            self.assertEqual(session.capture.record_count, 2)
            page = QueryRecords(session).execute(parse_query("att"))
            self.assertEqual(page.total, 1)
        finally:
            repo.close()
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
