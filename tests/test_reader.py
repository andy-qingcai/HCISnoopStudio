import os
import struct
import tempfile
import unittest

from hci_analyzer.domain.errors import UnsupportedFormatError
from hci_analyzer.domain.model.enums import PacketType
from hci_analyzer.infrastructure.btsnoop.reader import (
    MAGIC, BtsnoopReader, infer_packet_type,
)
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


def write_temp(data):
    fd, path = tempfile.mkstemp(suffix=".btsnoop")
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    return path


class ReaderTests(unittest.TestCase):
    def tearDown(self):
        if getattr(self, "path", None) and os.path.exists(self.path):
            os.remove(self.path)

    def test_reads_records(self):
        builder = BtsnoopBuilder()
        builder.command(year0_us(1), 0x0C03)
        builder.event(year0_us(2), 0x0E, b"\x01\x03\x0c\x00")
        self.path = write_temp(builder.to_bytes())
        reader = BtsnoopReader(self.path)
        header = reader.open()
        self.assertEqual(header.datalink, 1002)
        records = list(reader.iter_records())
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].packet_type, 0x01)
        self.assertEqual(records[1].packet_type, 0x04)
        reader.close()

    def test_bad_magic(self):
        self.path = write_temp(b"not a snoop file at all")
        with self.assertRaises(UnsupportedFormatError):
            BtsnoopReader(self.path).open()

    def test_unsupported_datalink(self):
        self.path = write_temp(MAGIC + struct.pack(">II", 1, 2001))
        with self.assertRaises(UnsupportedFormatError):
            BtsnoopReader(self.path).open()

    def test_truncated_payload(self):
        builder = BtsnoopBuilder()
        builder.command(year0_us(1), 0x0C03)
        data = builder.to_bytes()
        data = data[:-2]
        self.path = write_temp(data)
        reader = BtsnoopReader(self.path)
        reader.open()
        records = list(reader.iter_records())
        self.assertEqual(records, [])
        self.assertTrue(reader.truncated)
        reader.close()

    def test_zero_length_record_is_skipped(self):
        builder = BtsnoopBuilder()
        builder.raw_record(year0_us(1), b"")
        builder.command(year0_us(2), 0x0C03)
        self.path = write_temp(builder.to_bytes())
        reader = BtsnoopReader(self.path)
        reader.open()
        records = list(reader.iter_records())
        self.assertEqual(len(records), 1)
        self.assertEqual(reader.skipped_records, 1)
        reader.close()

    def test_concatenated_headers_are_skipped(self):
        builder = BtsnoopBuilder()
        builder.command(year0_us(1), 0x0C03)
        second = BtsnoopBuilder()
        second.command(year0_us(2), 0x0C03)
        self.path = write_temp(builder.to_bytes() + second.to_bytes())
        reader = BtsnoopReader(self.path)
        reader.open()
        records = list(reader.iter_records())
        self.assertEqual(len(records), 2)
        self.assertEqual(reader.concatenated_headers, 1)
        reader.close()

    def test_h1_packet_type_inference(self):
        builder = BtsnoopBuilder(datalink=1001)
        # H1: no type byte, flags decide command/event/ACL.
        builder.raw_record(year0_us(1), b"\x03\x0c\x00", flags=0x02)
        builder.raw_record(year0_us(2), b"\x0e\x04\x01\x03\x0c\x00", flags=0x03)
        builder.raw_record(year0_us(3), b"\x40\x00\x04\x00\xaa\xbb\xcc\xdd",
                           flags=0x01)
        self.path = write_temp(builder.to_bytes())
        reader = BtsnoopReader(self.path)
        header = reader.open()
        records = list(reader.iter_records())
        self.assertEqual(infer_packet_type(header.datalink, records[0]),
                         PacketType.COMMAND)
        self.assertEqual(infer_packet_type(header.datalink, records[1]),
                         PacketType.EVENT)
        self.assertEqual(infer_packet_type(header.datalink, records[2]),
                         PacketType.ACL)
        reader.close()


if __name__ == "__main__":
    unittest.main()
