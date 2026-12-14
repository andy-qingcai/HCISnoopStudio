"""Payload-level ATT/GATT inspection for filtering and export.

The columnar index answers connection/handle/UUID16 questions without touching
payloads.  Anything that needs value bytes (UUID regex, ATT value regex,
packet regex, deep hex search) goes through this module, on demand.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..domain.model.enums import PacketType
from ..domain.model.gatt import GattUuid
from ..domain.model.query import LogQuery
from ..domain.model.packet import AclFragment
from ..domain.services.decoder import parse_acl_header, u16
from ..domain.services.gatt_parser import AttPduInfo, att_value_search_text, inspect_att
from .acl import reassemble_acl_at
from .session import CaptureSession

_HEX_RE = re.compile(r"^[0-9A-Fa-f:\s]+$")


class AttInspector:
    """Extract ATT/GATT info from one record, reassembling ACL fragments if needed."""

    def __init__(self, session: CaptureSession) -> None:
        self.session = session

    def inspect(self, index: int) -> Optional[AttPduInfo]:
        capture = self.session.capture
        arrays = capture.index
        if not 0 <= index < capture.record_count:
            return None
        if arrays.packet_types[index] != PacketType.ACL:
            return None
        payload = self.session.repository.read_payload(capture, index)
        fragment = parse_acl_header(payload)
        if fragment is None or not fragment.is_first:
            return None
        # Fast path: the L2CAP PDU is complete in this first fragment.
        l2 = fragment.payload
        if len(l2) >= 4:
            declared = u16(l2, 0)
            cid = u16(l2, 2)
            if cid == 0x0004 and declared >= 0 and len(l2) >= 4 + declared:
                return inspect_att(l2[4:4 + declared])
        pdu = reassemble_acl_at(self.session, index)
        if pdu is None or pdu.cid != 0x0004:
            return None
        return inspect_att(pdu.payload)


class RecordPayloadFilter:
    """Callable predicate combining UUID/value/packet regex and deep hex search."""

    def __init__(self, session: CaptureSession, query: LogQuery) -> None:
        self.session = session
        self.query = query
        self._att = AttInspector(session)
        self._value_pattern = (query.value_regex.compiled()
                               if query.value_regex is not None else None)
        self._packet_pattern = (query.packet_regex.compiled()
                                if query.packet_regex is not None else None)
        self._uuid_filter = (query.gatt_uuid
                             if query.gatt_uuid is not None
                             and query.gatt_uuid.needs_payload else None)
        self._deep_needles = _hex_needles(query.text_terms) if query.deep else []

    def __call__(self, index: int) -> bool:
        payload = None
        if self._uuid_filter is not None or self._value_pattern is not None:
            info = self._att.inspect(index)
            if self._uuid_filter is not None:
                uuids = list(info.uuids) if info is not None else []
                arrays = self.session.capture.index
                for mapped in (arrays.uuid16s[index],
                               arrays.service_uuid16s[index]):
                    if mapped >= 0 and not any(
                            uuid.is_16 and uuid.short == mapped for uuid in uuids):
                        uuids.append(GattUuid.from_short(mapped))
                if not any(self._uuid_filter.matches(uuid) for uuid in uuids):
                    return False
            if self._value_pattern is not None:
                if info is None:
                    return False
                if not self._value_pattern.search(att_value_search_text(info.value)):
                    return False

        if self._packet_pattern is not None:
            payload = self._read_payload(index)
            if not self._packet_pattern.search(_packet_search_text(
                    self.session.capture.index.summary_at(index), payload)):
                return False

        if self._deep_needles:
            if payload is None:
                payload = self._read_payload(index)
            text = payload.hex().upper()
            if not all(needle in text for needle in self._deep_needles):
                return False
        return True

    def _read_payload(self, index: int) -> bytes:
        return self.session.repository.read_payload(self.session.capture, index)


def _is_hex(text: str) -> bool:
    try:
        int(text, 16)
        return True
    except ValueError:
        return False


def _hex_needles(terms: Tuple[str, ...]) -> List[str]:
    needles = []
    for term in terms:
        cleaned = term.replace(":", "").replace(" ", "")
        if len(cleaned) >= 2 and _HEX_RE.match(term) and _is_hex(cleaned):
            needles.append(cleaned.upper())
    return needles


def _packet_search_text(summary: str, payload: bytes) -> str:
    ascii_text = "".join(chr(b) if 32 <= b < 127 else "." for b in payload)
    return "%s|%s|%s|%s" % (summary, payload.hex(), payload.hex().upper(), ascii_text)
