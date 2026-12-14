import os
import struct
import tempfile
import unittest

from hci_analyzer.domain.model.enums import PacketCategory
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from hci_analyzer.infrastructure.index.text_pool import TextPool
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us


class TextPoolTests(unittest.TestCase):
    def test_append_get(self):
        pool = TextPool()
        pool.append("hello")
        pool.append("world")
        self.assertEqual(len(pool), 2)
        self.assertEqual(pool.get(0), "hello")
        self.assertEqual(pool.get(1), "world")
        data, offsets = pool.freeze()
        self.assertEqual(bytes(data), b"helloworld")
        self.assertEqual(list(offsets), [0, 5, 10])


class IndexTests(unittest.TestCase):
    def setUp(self):
        builder = BtsnoopBuilder()
        base = year0_us(1_767_000_000.0)
        builder.le_connection_complete(base, 0x40, "AA:BB:CC:DD:EE:FF")
        att = b"\x52" + struct.pack("<H", 0x12) + b"\x01\x02"
        l2 = struct.pack("<HH", len(att), 4) + att
        builder.acl(base + 1000, 0x40, 0b00, l2)
        builder.command(base + 2000, 0x0C03)
        fd, self.path = tempfile.mkstemp(suffix=".btsnoop")
        with os.fdopen(fd, "wb") as handle:
            handle.write(builder.to_bytes())
        self.repo = BtsnoopCaptureRepository()
        self.capture = self.repo.open(self.path)

    def tearDown(self):
        self.repo.close()
        os.remove(self.path)

    def test_columns_and_facts(self):
        index = self.capture.index
        self.assertEqual(index.record_count, 3)
        self.assertEqual(index.packet_types[0], 4)
        self.assertEqual(index.packet_types[1], 2)
        facts = index.facts_at(1)
        self.assertIs(facts.category, PacketCategory.ACL_ATT)
        self.assertEqual(facts.handle, 0x40)
        self.assertEqual(facts.cid, 4)
        self.assertIn("Write Command", facts.summary)

    def test_header_at(self):
        header = self.capture.index.header_at(0)
        self.assertIsNotNone(header.timestamp)
        self.assertEqual(header.flags.direction.short, "RX")
        self.assertEqual(self.capture.index.epoch_ids[1], 0)

    def test_statistics(self):
        stats = self.capture.statistics
        self.assertEqual(stats.record_count, 3)
        self.assertEqual(stats.connection_count, 1)
        self.assertEqual(stats.count(PacketCategory.ACL_ATT), 1)
        self.assertEqual(stats.count(PacketCategory.COMMAND), 1)


if __name__ == "__main__":
    unittest.main()
