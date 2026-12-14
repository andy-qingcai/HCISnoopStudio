import csv
import os
import struct
import tempfile
import unittest

from hci_analyzer.application.export_records import (
    ExportColumn, ExportRecords, ExportScope,
)
from hci_analyzer.application.open_capture import OpenCapture
from hci_analyzer.domain.services.query_parser import parse_query
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from hci_analyzer.infrastructure.export.csv_exporter import CsvExporter
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


class GattExportTests(unittest.TestCase):
    def setUp(self):
        b = BtsnoopBuilder()
        base = year0_us(1_767_000_000.0)
        b.le_connection_complete(base, 0x40, "AA:BB:CC:DD:EE:FF")
        b.att(base + 100_000, 0x40, 4, 0x1B,
              struct.pack("<H", 0x0012) + b"temp=31", direction_tx=False)
        b.att(base + 150_000, 0x40, 4, 0x1B,
              struct.pack("<H", 0x0013) + b"temp=99", direction_tx=False)
        b.att(base + 250_000, 0x40, 4, 0x1B,
              struct.pack("<H", 0x0012) + b"temp=32", direction_tx=False)
        att = (bytes([7]) + struct.pack("<H", 0x0012) + b"\x12"
               + struct.pack("<H", 0x0013) + struct.pack("<H", 0x2A4D))
        b.att(base + 300_000, 0x40, 4, 0x09, att)
        fd, self.path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(b.to_bytes())
        self.repo = BtsnoopCaptureRepository()
        self.session = OpenCapture(self.repo).execute(self.path).session
        self.out = self.path + ".csv"

    def tearDown(self):
        self.repo.close()
        os.remove(self.path)
        if os.path.exists(self.out):
            os.remove(self.out)

    def export(self, query_text, columns):
        return ExportRecords(CsvExporter()).execute(
            self.session, ExportScope.FILTERED, self.out,
            columns=columns, query=parse_query(query_text))

    def read_rows(self):
        with open(self.out, "r", encoding="utf-8", newline="") as handle:
            return list(csv.reader(handle))

    def test_delta_columns_for_att_handle(self):
        report = self.export(
            "att_handle:0x12 value:/temp=/",
            (ExportColumn.INDEX, ExportColumn.ATT_HANDLE,
             ExportColumn.DELTA_PREV_MS, ExportColumn.DELTA_PREV_GROUP_MS,
             ExportColumn.DELTA_FIRST_MS, ExportColumn.OCCURRENCE,
             ExportColumn.SUMMARY))
        self.assertEqual(report.rows, 2)
        rows = self.read_rows()
        self.assertEqual(rows[1][1], "0x0012")
        self.assertEqual(rows[1][2], "")          # first row: no previous
        self.assertEqual(rows[1][3], "")
        self.assertEqual(rows[1][4], "0.000")
        self.assertEqual(rows[1][5], "1")
        self.assertEqual(rows[2][2], "150.000")    # 250ms - 100ms
        self.assertEqual(rows[2][3], "150.000")    # same ATT handle
        self.assertEqual(rows[2][4], "150.000")
        self.assertEqual(rows[2][5], "2")

    def test_uuid_and_value_columns(self):
        report = self.export(
            "uuid:2a4d",
            (ExportColumn.INDEX, ExportColumn.ATT_HANDLE,
             ExportColumn.GATT_UUID, ExportColumn.ATT_VALUE_HEX))
        self.assertEqual(report.rows, 1)
        rows = self.read_rows()
        self.assertEqual(rows[1][1], "0x0012")
        self.assertEqual(rows[1][2], "0x2A4D")
        self.assertEqual(rows[1][3], "1213004D2A")

    def test_uuid_regex_export(self):
        report = self.export("uuid:/2a4/", (ExportColumn.INDEX,))
        self.assertEqual(report.rows, 1)

    def test_packet_regex_export(self):
        report = self.export("regex:/1B12/", (ExportColumn.INDEX,))
        self.assertGreaterEqual(report.rows, 2)


if __name__ == "__main__":
    unittest.main()
