import struct
import unittest

from hci_analyzer.domain.model.gatt import (
    GattUuid, GattUuidFilter, RegexFilter,
)
from hci_analyzer.domain.services.gatt_parser import (
    att_value_search_text, inspect_att,
)


class GattUuidTests(unittest.TestCase):
    def test_short_uuid_expands_to_base(self):
        uuid = GattUuid.from_le_bytes(b"\x4d\x2a")
        self.assertTrue(uuid.is_16)
        self.assertEqual(uuid.short, 0x2A4D)
        self.assertEqual(uuid.canonical,
                         "00002a4d-0000-1000-8000-00805f9b34fb")
        self.assertEqual(uuid.label, "0x2A4D")

    def test_full_base_uuid_detected_as_short(self):
        canonical = bytes.fromhex("00002a4d00001000800000805f9b34fb")
        uuid = GattUuid.from_le_bytes(bytes(reversed(canonical)))
        self.assertTrue(uuid.is_16)
        self.assertEqual(uuid.short, 0x2A4D)

    def test_vendor_128_bit(self):
        value = int("1234567890abcdef1234567890abcdef", 16)
        uuid = GattUuid.from_le_bytes(value.to_bytes(16, "little"))
        self.assertFalse(uuid.is_16)
        self.assertEqual(uuid.label, "12345678-90ab-cdef-1234-567890abcdef")

    def test_filters(self):
        uuid = GattUuid.from_short(0x2A4D)
        for text in ("2a4d", "0x2A4D", "00002a4d-0000-1000-8000-00805f9b34fb"):
            f = GattUuidFilter.parse(text)
            self.assertTrue(f.matches(uuid), text)
            self.assertIsNotNone(f.exact_short)
        regex = GattUuidFilter.parse("/2a4/i")
        self.assertTrue(regex.matches(uuid))
        self.assertTrue(regex.needs_payload)

    def test_regex_literal_flags(self):
        f = RegexFilter.parse("/TEMP=3\\d/i")
        self.assertEqual(f.flags, "i")
        self.assertTrue(f.search("temp=31"))
        with self.assertRaises(ValueError):
            RegexFilter.parse("/unterminated")


class AttParserTests(unittest.TestCase):
    def test_notification(self):
        pdu = b"\x1b" + struct.pack("<H", 0x0012) + b"temp=31"
        info = inspect_att(pdu)
        self.assertEqual(info.opcode, 0x1B)
        self.assertEqual(info.att_handle, 0x0012)
        self.assertEqual(info.value, b"temp=31")
        self.assertEqual(info.uuids, ())

    def test_characteristic_declaration_response(self):
        # Read By Type Response: length=7, handle=0x0012,
        # value=props(0x12), value_handle(0x0013), UUID(0x2A4D)
        att = (bytes([7]) + struct.pack("<H", 0x0012) + b"\x12"
               + struct.pack("<H", 0x0013) + struct.pack("<H", 0x2A4D))
        info = inspect_att(b"\x09" + att)
        self.assertEqual(info.att_handle, 0x0012)
        self.assertEqual(info.first_uuid_short, 0x2A4D)
        self.assertEqual(info.uuids[0].label, "0x2A4D")

    def test_read_by_group_type_response(self):
        # length=6: start=0x0001, end=0x000B, UUID=0x180F
        att = (bytes([6]) + struct.pack("<H", 1) + struct.pack("<H", 0x000B)
               + struct.pack("<H", 0x180F))
        info = inspect_att(b"\x11" + att)
        self.assertEqual(info.handles, (1, 0x000B))
        self.assertEqual(info.first_uuid_short, 0x180F)

    def test_find_information_response(self):
        att = bytes([1]) + struct.pack("<H", 0x0010) + struct.pack("<H", 0x2A00)
        info = inspect_att(b"\x05" + att)
        self.assertEqual(info.uuids[0].short, 0x2A00)

    def test_value_search_text_contains_hex_and_ascii(self):
        text = att_value_search_text(b"AB")
        self.assertIn("4142", text)
        self.assertIn("AB", text)


if __name__ == "__main__":
    unittest.main()
