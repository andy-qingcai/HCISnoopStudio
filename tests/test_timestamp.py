import unittest

from hci_analyzer.infrastructure.btsnoop.timestamp import (
    BTSNOOP_EPOCH_US, detect_time_base, normalize_timestamp,
)
from hci_analyzer.domain.model.enums import TimeBase


class TimestampTests(unittest.TestCase):
    def test_year_zero_and_unix_agree(self):
        unix_us = 1_767_000_000_000_000
        a = normalize_timestamp(BTSNOOP_EPOCH_US + unix_us)
        b = normalize_timestamp(unix_us)
        self.assertEqual(a.utc_ns, b.utc_ns)
        self.assertIs(a.time_base, TimeBase.YEAR_ZERO)
        self.assertIs(b.time_base, TimeBase.UNIX_EPOCH)

    def test_zero_is_flagged_inferred(self):
        ts = normalize_timestamp(0)
        self.assertTrue(ts.inferred)
        self.assertEqual(ts.utc_ns, 0)

    def test_detect_time_base(self):
        self.assertIs(detect_time_base(BTSNOOP_EPOCH_US + 1), TimeBase.YEAR_ZERO)
        self.assertIs(detect_time_base(1_700_000_000_000_000), TimeBase.UNIX_EPOCH)
        self.assertIs(detect_time_base(0), TimeBase.UNKNOWN)

    def test_corrupt_timestamp_is_clamped(self):
        ts = normalize_timestamp(0xFFFFFFFFFFFFFFFF)
        self.assertTrue(ts.inferred)
        self.assertEqual(ts.utc_ns, 0)

    def test_iso_format_has_millis(self):
        ts = normalize_timestamp(BTSNOOP_EPOCH_US + 1_700_000_000_123_456)
        self.assertTrue(ts.iso_utc().endswith(".123Z"))
        self.assertEqual(ts.iso_utc()[:4], "2023")


if __name__ == "__main__":
    unittest.main()
