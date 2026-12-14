import unittest

from hci_analyzer.domain.model.enums import Direction, PacketCategory, RecordKind
from hci_analyzer.domain.model.values import (
    BtAddress, Handle, RecordFlags, Status, TimeRange,
)


class ValueObjectTests(unittest.TestCase):
    def test_address_is_canonical_and_reverses_hci_bytes(self):
        address = BtAddress.from_hci(bytes.fromhex("665544332211"))
        self.assertEqual(str(address), "11:22:33:44:55:66")
        self.assertTrue(address.matches_prefix("11:22"))
        self.assertTrue(address.matches_prefix("1122"))
        self.assertFalse(address.matches_prefix("22"))

    def test_address_parse_requires_six_bytes(self):
        self.assertEqual(str(BtAddress.parse("AA:BB:CC:DD:EE:FF")),
                         "AA:BB:CC:DD:EE:FF")
        with self.assertRaises(ValueError):
            BtAddress.parse("AA:BB")

    def test_handle_bounds(self):
        self.assertEqual(str(Handle(0x40)), "0x0040")
        with self.assertRaises(ValueError):
            Handle(0x1000)

    def test_flags(self):
        tx = RecordFlags.from_raw(0x00)
        self.assertIs(tx.direction, Direction.HOST_TO_CONTROLLER)
        self.assertIs(tx.kind, RecordKind.DATA)
        cmd = RecordFlags.from_raw(0x02)
        self.assertTrue(cmd.is_command_or_event)
        self.assertIs(cmd.direction, Direction.HOST_TO_CONTROLLER)
        evt = RecordFlags.from_raw(0x03)
        self.assertIs(evt.direction, Direction.CONTROLLER_TO_HOST)

    def test_status(self):
        self.assertTrue(Status.from_int(0).is_success)
        self.assertTrue(Status.from_int(0x12).is_error)
        self.assertFalse(Status.from_int(-1).present)

    def test_time_range_half_open(self):
        r = TimeRange(10, 20)
        self.assertTrue(r.contains(10))
        self.assertTrue(r.contains(19))
        self.assertFalse(r.contains(20))
        self.assertTrue(TimeRange(20, 10).is_empty)

    def test_category_acl_group(self):
        self.assertTrue(PacketCategory.ACL_ATT.is_acl)
        self.assertTrue(PacketCategory.ACL_OTHER.is_acl)
        self.assertFalse(PacketCategory.EVENT.is_acl)


if __name__ == "__main__":
    unittest.main()
