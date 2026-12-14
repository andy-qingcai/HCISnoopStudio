import calendar
import os
import struct
import tempfile
import unittest

from hci_analyzer.domain.errors import QuerySyntaxError
from hci_analyzer.domain.model.enums import Direction
from hci_analyzer.domain.model.values import BtAddress
from hci_analyzer.domain.services.query_matcher import QueryMatcher
from hci_analyzer.domain.services.query_parser import parse_query, parse_time_bound
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


class ParserTests(unittest.TestCase):
    def test_structured_keys(self):
        q = parse_query("att write status!=0 dir:tx handle:0x40 len:>=10")
        self.assertEqual(q.text_terms, ("att", "write"))
        self.assertEqual(q.direction, Direction.HOST_TO_CONTROLLER)
        self.assertEqual(q.handle, 0x40)
        self.assertEqual(q.length_min, 10)
        self.assertTrue(q.status.matches(3))
        self.assertFalse(q.status.matches(0))

    def test_categories_and_address(self):
        q = parse_query("cat:att,smp addr:aa:bb")
        self.assertEqual(len(q.categories), 2)
        self.assertTrue(q.address.matches(
            BtAddress.parse("AA:BB:CC:DD:EE:FF")))

    def test_time_relative_and_absolute(self):
        q = parse_query("t:1.5-2.5")
        self.assertTrue(q.time_relative)
        self.assertEqual(q.time_range.start_ns, 1_500_000_000)
        q = parse_query("t@1700000000-1700000010")
        self.assertFalse(q.time_relative)
        self.assertEqual(q.time_range.start_ns, 1_700_000_000 * 1_000_000_000)

    def test_quoted_phrase(self):
        q = parse_query('"write request" att')
        self.assertEqual(q.text_terms, ("write request", "att"))

    def test_time_bounds(self):
        ns, rel = parse_time_bound("+1.5s")
        self.assertTrue(rel)
        self.assertEqual(ns, 1_500_000_000)
        ns, rel = parse_time_bound("1500ms")
        self.assertTrue(rel)
        self.assertEqual(ns, 1_500_000_000)
        ns, rel = parse_time_bound("@1700000000")
        self.assertFalse(rel)
        self.assertEqual(ns, 1_700_000_000 * 1_000_000_000)
        ns, rel = parse_time_bound("2026-12-15T10:00:00Z")
        self.assertFalse(rel)
        self.assertGreater(ns, 1_700_000_000 * 1_000_000_000)

    def test_naive_iso_is_utc(self):
        ns, rel = parse_time_bound("2026-12-15T10:00:00")
        expected = calendar.timegm((2026, 12, 15, 10, 0, 0)) * 1_000_000_000
        self.assertFalse(rel)
        self.assertEqual(ns, expected)

    def test_since_until_tokens(self):
        q = parse_query("since:+1s until:2s")
        self.assertTrue(q.time_range.start_relative)
        self.assertTrue(q.time_range.end_relative)
        self.assertEqual(q.time_range.start_ns, 1_000_000_000)
        self.assertEqual(q.time_range.end_ns, 2_000_000_000)
        q = parse_query("from:@1767000000.5 to:@1767000002")
        self.assertFalse(q.time_range.start_relative)
        self.assertFalse(q.time_range.end_relative)

    def test_time_range_rejects_reversed_order(self):
        with self.assertRaises(QuerySyntaxError):
            parse_query("since:2s until:1s")

    def test_unknown_key(self):
        with self.assertRaises(QuerySyntaxError):
            parse_query("foo:bar")

    def test_bare_address_is_not_a_key(self):
        q = parse_query("AA:BB:CC:DD:EE:FF")
        self.assertIsNotNone(q.address)


class MatcherTests(unittest.TestCase):
    def setUp(self):
        builder = BtsnoopBuilder()
        base = year0_us(1_767_000_000.0)
        builder.le_connection_complete(base, 0x40, "AA:BB:CC:DD:EE:FF")
        att = b"\x52" + struct.pack("<H", 0x0012) + b"\xAA\xBB"
        l2 = struct.pack("<HH", len(att), 4) + att
        builder.acl(base + 1000, 0x40, 0b00, l2, direction_tx=True)
        builder.command(base + 2000, 0x200A, b"\x01")
        builder.event(base + 3000, 0x05,
                      b"\x00" + struct.pack("<H", 0x40) + b"\x13")
        fd, self.path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(builder.to_bytes())
        self.repo = BtsnoopCaptureRepository()
        self.capture = self.repo.open(self.path)
        self.matcher = QueryMatcher(self.capture.connections)

    def tearDown(self):
        self.repo.close()
        os.remove(self.path)

    def execute(self, text):
        return self.matcher.execute(self.capture.index, parse_query(text))

    def test_text_case_insensitive(self):
        self.assertEqual(self.execute("ATT").total, 1)
        self.assertEqual(self.execute("write").total, 1)

    def test_multiple_terms_are_anded(self):
        self.assertEqual(self.execute("att write").total, 1)
        self.assertEqual(self.execute("att reset").total, 0)

    def test_handle_address_and_direction(self):
        self.assertEqual(self.execute("handle:0x40").total, 3)
        self.assertEqual(self.execute("addr:aa:bb").total, 3)
        self.assertEqual(self.execute("dir:tx att").total, 1)

    def test_status_and_length(self):
        self.assertEqual(self.execute("status!=0").total, 0)
        self.assertEqual(self.execute("len:>10").total, 2)
        self.assertEqual(self.execute("len:<=10").total, 2)

    def test_time_filters(self):
        # Base is 1767000000.000; records are at +0, +1ms, +2ms, +3ms.
        self.assertEqual(self.execute("since:+1.5ms").total, 2)
        self.assertEqual(self.execute("until:+2.5ms").total, 3)
        self.assertEqual(self.execute("since:+0.5ms until:+2.5ms").total, 2)
        self.assertEqual(self.execute("since:@1767000000.0015").total, 2)

    def test_empty_query_matches_all(self):
        self.assertEqual(self.execute("").total, 4)
        self.assertTrue(parse_query("").is_empty)

    def test_epoch_filter(self):
        self.assertEqual(self.execute("epoch:0").total, 3)

    def test_advertising_address_matches_without_epoch(self):
        builder = BtsnoopBuilder()
        base = year0_us(1_767_000_000.0)
        builder.le_advertising_report(base, "11:22:33:44:55:66")
        fd, path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(builder.to_bytes())
        repo = BtsnoopCaptureRepository()
        try:
            capture = repo.open(path)
            matcher = QueryMatcher(capture.connections)
            result = matcher.execute(capture.index, parse_query("addr:11:22"))
            self.assertEqual(result.total, 1)
        finally:
            repo.close()
            os.remove(path)


class ExtraFlagTests(unittest.TestCase):
    def test_truncated_filter_and_stats(self):
        builder = BtsnoopBuilder()
        base = year0_us(1_767_000_000.0)
        data = bytes([0x01]) + struct.pack("<H", 0x0C03) + b"\x00"
        builder.raw_record(base, data)
        builder.raw_record(base + 1000, data, original_length=len(data) + 8)
        fd, path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(builder.to_bytes())
        repo = BtsnoopCaptureRepository()
        try:
            capture = repo.open(path)
            self.assertEqual(capture.statistics.truncated_records, 1)
            matcher = QueryMatcher(capture.connections)
            self.assertEqual(matcher.execute(capture.index,
                             parse_query("truncated:true")).total, 1)
            self.assertEqual(matcher.execute(capture.index,
                             parse_query("truncated:false")).total, 1)
        finally:
            repo.close()
            os.remove(path)

    def test_inferred_epoch_when_no_connection_complete(self):
        builder = BtsnoopBuilder()
        base = year0_us(1_767_000_000.0)
        att = b"\x1b" + struct.pack("<H", 0x12) + b"\x01"
        l2 = struct.pack("<HH", len(att), 4) + att
        builder.acl(base, 0x40, 0b00, l2, direction_tx=False)
        fd, path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(builder.to_bytes())
        repo = BtsnoopCaptureRepository()
        try:
            capture = repo.open(path)
            self.assertEqual(len(capture.connections), 1)
            self.assertIn("inferred", capture.connections[0].evidence)
            self.assertTrue(any("inferred" in note for note in capture.notes))
        finally:
            repo.close()
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
