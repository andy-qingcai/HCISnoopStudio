import struct
import unittest

from hci_analyzer.domain.model.enums import PacketCategory
from hci_analyzer.domain.model.packet import AclFragment
from hci_analyzer.domain.services.decoder import (
    AclStreamReassembler, ProtocolDecoder, ShallowDecoder,
)


def acl_payload(l2, handle=0x0040, pb=0):
    return struct.pack("<HH", handle | (pb << 12), len(l2)) + l2


def l2(att, cid=0x0004):
    return struct.pack("<HH", len(att), cid) + att


class PbFlagTests(unittest.TestCase):
    def test_core_5_4_semantics(self):
        self.assertTrue(AclFragment(0x40, 0b00, 0).is_first)
        self.assertTrue(AclFragment(0x40, 0b10, 0).is_first)
        self.assertTrue(AclFragment(0x40, 0b01, 0).is_continuation)
        third = AclFragment(0x40, 0b11, 0)
        self.assertFalse(third.is_first)
        self.assertFalse(third.is_continuation)


class ShallowDecoderTests(unittest.TestCase):
    def test_att_write_command(self):
        decoder = ShallowDecoder()
        att = b"\x52" + struct.pack("<H", 0x0012) + b"\xAA\xBB"
        facts = decoder.analyze(2, acl_payload(l2(att)))
        self.assertIs(facts.category, PacketCategory.ACL_ATT)
        self.assertEqual(facts.subtype, 0x52)
        self.assertEqual(facts.handle, 0x0040)
        self.assertIn("Write Command", facts.summary)
        self.assertIn("0x0012", facts.summary)

    def test_att_error_response_handle_order(self):
        decoder = ShallowDecoder()
        att = b"\x01" + b"\x0a" + struct.pack("<H", 0x00FF) + b"\x01"
        facts = decoder.analyze(2, acl_payload(l2(att)))
        self.assertEqual(facts.status, 0x01)
        self.assertIn("0x00FF", facts.summary)

    def test_rfcomm_classification_from_signaling(self):
        decoder = ShallowDecoder()
        request = bytes([0x02, 0x01]) + struct.pack("<H", 4) + struct.pack(
            "<HH", 0x0003, 0x0041)
        decoder.analyze(2, acl_payload(l2(request, cid=0x0001)))
        data = decoder.analyze(2, acl_payload(l2(b"\x03\x3f\x01", cid=0x0041)))
        self.assertIs(data.category, PacketCategory.ACL_RFCOMM)

    def test_credit_based_request_scid_at_offset_8(self):
        decoder = ShallowDecoder()
        # code 0x17: SPSM, MTU, MPS, credits, SCID
        request = bytes([0x17, 0x01]) + struct.pack("<H", 10) + struct.pack(
            "<HHHHH", 0x0003, 100, 100, 10, 0x0045)
        decoder.analyze(2, acl_payload(l2(request, cid=0x0001)))
        data = decoder.analyze(2, acl_payload(l2(b"\x00", cid=0x0045)))
        self.assertIs(data.category, PacketCategory.ACL_RFCOMM)


class ReassemblyTests(unittest.TestCase):
    def test_two_fragments(self):
        att = b"\x12" + struct.pack("<H", 0x0012) + bytes(range(30))
        pdu = l2(att)
        first, rest = pdu[:20], pdu[20:]
        reassembler = AclStreamReassembler()
        self.assertIsNone(reassembler.feed(
            10, AclFragment(0x40, 0b00, 0, first), 0))
        result = reassembler.feed(
            11, AclFragment(0x40, 0b01, 0, rest), 0)
        self.assertIsNotNone(result)
        self.assertEqual(result.start_index, 10)
        self.assertEqual(result.end_index, 11)
        self.assertEqual(result.cid, 0x0004)
        self.assertEqual(result.payload, att)

    def test_reserved_pb_is_ignored(self):
        reassembler = AclStreamReassembler()
        self.assertIsNone(reassembler.feed(
            1, AclFragment(0x40, 0b11, 0, b"\x00\x00\x04\x00"), 0))

    def test_continuation_without_start(self):
        reassembler = AclStreamReassembler()
        self.assertIsNone(reassembler.feed(
            5, AclFragment(0x40, 0b01, 0, b"\x00\x00\x04\x00"), 0))


class DeepDecoderTests(unittest.TestCase):
    def test_att_error_layer(self):
        att = b"\x01\x0a" + struct.pack("<H", 0x00FF) + b"\x01"
        acl = acl_payload(l2(att))
        decoded = ProtocolDecoder().decode(2, acl)
        text = decoded.text()
        self.assertIn("Error Response", text)
        self.assertIn("0x00FF", text)
        self.assertIn("Invalid Handle", text)
        self.assertEqual(decoded.att_opcode, 0x01)

    def test_command_complete_return_params(self):
        params = b"\x01" + struct.pack("<H", 0x1009) + b"\x00" + bytes.fromhex(
            "665544332211")
        event = bytes([0x0E, len(params)]) + params
        decoded = ProtocolDecoder().decode(4, event)
        text = decoded.text()
        self.assertIn("Read BD_ADDR", text)
        self.assertIn("11:22:33:44:55:66", text)

    def test_iso_complete_sdu(self):
        payload = b"\x11\x22\x33\x44"
        word = 0x0002 | (2 << 12)
        iso = (struct.pack("<HH", word, len(payload))
               + struct.pack("<HH", 7, len(payload)) + payload)
        decoded = ProtocolDecoder().decode(5, iso)
        text = decoded.text()
        self.assertIn("0x0002", text)
        self.assertIn("Packet Sequence Number: 7", text)
        self.assertIn("complete SDU", text)
        self.assertIn("11 22 33 44", text)

    def test_iso_first_fragment_layout(self):
        payload = b"\xAA\xBB"
        word = 0x0002 | (0 << 12)
        iso = (struct.pack("<HH", word, len(payload))
               + struct.pack("<HH", 9, len(payload)) + payload)
        decoded = ProtocolDecoder().decode(5, iso)
        self.assertIn("first", decoded.text())
        self.assertIn("AA BB", decoded.text())


if __name__ == "__main__":
    unittest.main()
