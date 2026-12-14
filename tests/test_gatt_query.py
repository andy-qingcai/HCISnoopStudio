import os
import struct
import tempfile
import unittest

from hci_analyzer.application.open_capture import OpenCapture
from hci_analyzer.application.query_records import QueryRecords
from hci_analyzer.domain.errors import QuerySyntaxError
from hci_analyzer.domain.services.query_parser import parse_query
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


def build_capture():
    b = BtsnoopBuilder()
    base = year0_us(1_767_000_000.0)
    b.le_connection_complete(base, 0x40, "AA:BB:CC:DD:EE:FF")
    # Primary service 0x1812 covers handles 0x0001..0x0FFF.
    b.att(base + 50_000, 0x40, 4, 0x11,
          bytes([6]) + struct.pack("<HHH", 0x0001, 0x0FFF, 0x1812),
          direction_tx=False)
    # Read By Type Response: characteristic declaration 0x2A4D; its value
    # handle is 0x0013, so later notifications on 0x0013 inherit the UUID.
    att = (bytes([7]) + struct.pack("<H", 0x0012) + b"\x12"
           + struct.pack("<H", 0x0013) + struct.pack("<H", 0x2A4D))
    b.att(base + 60_000, 0x40, 4, 0x09, att)
    # HID report notifications on 0x0012 / 0x0013
    b.att(base + 100_000, 0x40, 4, 0x1B,
          struct.pack("<H", 0x0012) + b"temp=31", direction_tx=False)
    b.att(base + 150_000, 0x40, 4, 0x1B,
          struct.pack("<H", 0x0013) + b"temp=99", direction_tx=False)
    b.att(base + 250_000, 0x40, 4, 0x1B,
          struct.pack("<H", 0x0012) + b"temp=32", direction_tx=False)
    fd, path = tempfile.mkstemp(suffix=".btsnoop")
    with os.fdopen(fd, "wb") as handle:
        handle.write(b.to_bytes())
    return path


class GattQueryTests(unittest.TestCase):
    def setUp(self):
        self.path = build_capture()
        self.repo = BtsnoopCaptureRepository()
        self.session = OpenCapture(self.repo).execute(self.path).session

    def tearDown(self):
        self.repo.close()
        os.remove(self.path)

    def query(self, text, page_size=100):
        return QueryRecords(self.session).execute(
            parse_query(text), page_size=page_size)

    def test_att_handle_filter(self):
        page = self.query("att_handle:0x12")
        self.assertEqual(page.total, 3)  # 2 notifications + declaration response

    def test_att_handle_range(self):
        page = self.query("att_handle:0x10-0x13")
        self.assertEqual(page.total, 4)

    def test_value_regex(self):
        page = self.query("value:/temp=3\\d/")
        self.assertEqual(page.total, 2)
        self.assertEqual(page.rows[0].att_handle, "0x0012")

    def test_value_regex_case_insensitive(self):
        page = self.query("value:/TEMP=31/i")
        self.assertEqual(page.total, 1)

    def test_uuid_exact_fast_path(self):
        # Declaration response + the notification on its value handle 0x0013.
        page = self.query("uuid:2a4d")
        self.assertEqual(page.total, 2)
        self.assertIn("uuid=0x2A4D", page.rows[0].summary)

    def test_uuid_regex_payload_path(self):
        page = self.query("uuid:/2a4/")
        self.assertEqual(page.total, 2)

    def test_service_uuid_matches_characteristic_traffic(self):
        page = self.query("uuid:1812")
        self.assertEqual(page.total, 5)

    def test_service_uuid_plus_value_regex(self):
        page = self.query("uuid:1812 value:/temp=3\\d/")
        self.assertEqual(page.total, 2)

    def test_combined_connection_handle_value(self):
        page = self.query("handle:0x40 att_handle:0x12 value:/temp=32/")
        self.assertEqual(page.total, 1)

    def test_packet_regex(self):
        page = self.query("regex:/1B12/")
        self.assertGreaterEqual(page.total, 1)

    def test_invalid_filters(self):
        with self.assertRaises(QuerySyntaxError):
            parse_query("uuid:notauuid")
        with self.assertRaises(QuerySyntaxError):
            parse_query("value:/unterminated")


if __name__ == "__main__":
    unittest.main()
