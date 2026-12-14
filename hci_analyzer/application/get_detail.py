"""GetRecordDetail use case (deep decode + ACL reassembly)."""
from __future__ import annotations

import struct
from typing import Optional

from ..domain.model.enums import PacketType
from ..domain.services.decoder import ProtocolDecoder, hex_dump, parse_acl_header
from .acl import MAX_FRAGMENT_WINDOW, reassemble_acl_at
from .dto import RecordDetail
from .session import CaptureSession
from .timefmt import format_time


class GetRecordDetail:
    def __init__(self, decoder: Optional[ProtocolDecoder] = None) -> None:
        self.decoder = decoder or ProtocolDecoder()

    def execute(self, session: CaptureSession, index: int,
                time_style: str = "utc") -> RecordDetail:
        capture = session.capture
        index_arrays = capture.index
        if not 0 <= index < capture.record_count:
            raise IndexError("record index out of range: %r" % index)
        payload = session.repository.read_payload(capture, index)
        raw = session.repository.read_record_bytes(capture, index)
        packet_type = index_arrays.packet_types[index]
        notes = []
        l2cap_bytes = None
        fragment_start = fragment_end = -1

        if packet_type == PacketType.ACL:
            pdu = reassemble_acl_at(session, index)
            if pdu is not None:
                l2cap_bytes = struct.pack("<HH", pdu.declared_length, pdu.cid) + pdu.payload
                fragment_start, fragment_end = pdu.start_index, pdu.end_index
                if pdu.end_index > pdu.start_index:
                    notes.append("reassembled from records #%d..#%d" %
                                 (pdu.start_index, pdu.end_index))
            else:
                frag = parse_acl_header(payload)
                if frag is not None and frag.is_continuation:
                    notes.append("continuation fragment without a complete PDU in the "
                                 "previous %d records" % MAX_FRAGMENT_WINDOW)
                elif frag is not None and frag.is_first:
                    notes.append("incomplete L2CAP reassembly")

        decoded = self.decoder.decode(
            packet_type, payload,
            l2cap_bytes=l2cap_bytes,
            fragment_start=fragment_start,
            fragment_end=fragment_end,
        )
        if index_arrays.lengths[index] < index_arrays.orig_lengths[index]:
            notes.append("record truncated (%d of %d bytes)" % (
                index_arrays.lengths[index], index_arrays.orig_lengths[index]))
        if decoded.fragment_start >= 0 and decoded.fragment_count > 1:
            notes.append("fragment range #%d..#%d" % (
                decoded.fragment_start, decoded.fragment_end))

        return RecordDetail(
            index=index,
            time_text=format_time(index_arrays.timestamps_ns[index], time_style),
            direction="TX" if (index_arrays.flags[index] & 1) == 0 else "RX",
            packet_type=packet_type,
            summary=decoded.summary,
            decoded=decoded,
            hex_dump=hex_dump(raw, 65536),
            raw_length=len(raw),
            notes=tuple(notes),
        )
