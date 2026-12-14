import base64
import os
import struct
import tempfile
import unittest
import zlib

from hci_analyzer.infrastructure.btsnoop.btsnooz import (
    decode_btsnooz, decode_btsnooz_file,
)
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from hci_analyzer.infrastructure.btsnoop.timestamp import BTSNOOP_EPOCH_US


def make_blob(version=1):
    # Record data excludes the H4 type byte; length includes it.
    records = [
        bytes([0x0E, 0x04, 1, 0x03, 0x0C, 0]),
        bytes([0x0E, 0x04, 1, 0x09, 0x10, 0]),
    ]
    if version == 1:
        body = bytearray()
        for data in records:
            body += struct.pack("<HIb", len(data) + 1, 100, 0x10) + data
    else:
        body = bytearray()
        for data in records:
            body += struct.pack("<HHIb", len(data) + 1, len(data) + 1, 100,
                                0x10) + data
    last = 1_767_000_000_000_000  # Unix microseconds
    return bytes([version]) + struct.pack("<Q", last) + zlib.compress(bytes(body))


class BtsnoozTests(unittest.TestCase):
    def test_v1_and_v2_decode(self):
        for version in (1, 2):
            output = decode_btsnooz(make_blob(version))
            self.assertTrue(output.startswith(b"btsnoop\x00"))
            self.assertEqual(output[12:16], struct.pack(">I", 1002))
            # Two 24-byte record headers + 2*(1+6) data bytes
            self.assertEqual(len(output), 16 + 2 * 24 + 14)

    def test_repository_autodetects_raw_btsnooz(self):
        fd, path = tempfile.mkstemp(suffix=".btsnooz")
        with os.fdopen(fd, "wb") as handle:
            handle.write(make_blob(2))
        repo = BtsnoopCaptureRepository()
        try:
            capture = repo.open(path)
            self.assertEqual(capture.record_count, 2)
            self.assertIn("Command Complete", capture.index.summary_at(0))
            self.assertTrue(any("btsnooz" in note for note in capture.notes))
        finally:
            repo.close()
            os.remove(path)

    def test_bugreport_marker_extraction(self):
        blob = make_blob(1)
        text = "--- BEGIN:BTSNOOP_LOG_SUMMARY\n"
        encoded = base64.b64encode(blob).decode("ascii")
        text += encoded + "\n--- END:BTSNOOP_LOG_SUMMARY\n"
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        try:
            self.assertIsNotNone(decode_btsnooz_file(path))
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
