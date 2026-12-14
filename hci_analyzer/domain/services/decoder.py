"""HCI / L2CAP / ATT / SMP decoding.

Two entry points:

* ``ShallowDecoder.analyze(packet_type, payload) -> RecordFacts`` runs during
  indexing.  It parses only what is needed for categorization, search and the
  one-line summary, and keeps a tiny per-capture CID->PSM registry so that
  dynamic L2CAP channels can be labelled SDP/RFCOMM.
* ``ProtocolDecoder.decode(packet_type, payload, l2cap_bytes=None) ->
  DecodedPacket`` runs on demand for the detail pane, producing a layer tree
  with the full (best-effort) field breakdown.

Both share the constant tables in ``tables.py`` and the low-level helpers in
this module so their naming cannot drift.

Packet payloads here exclude the btsnoop/H4 one-byte packet type indicator.
All multi-byte HCI/L2CAP fields are little-endian (except btsnoop's own file
and record headers, which are big-endian and handled in the reader).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from ..errors import ReassemblyError
from ..model.enums import PacketCategory, PacketType
from ..model.packet import AclFragment, DecodedPacket, HciCommand, HciEvent, LayerNode
from ..model.record import RecordFacts
from ..model.values import NO_CID, NO_HANDLE, NO_STATUS
from . import tables
from .gatt_parser import inspect_att

MAX_SUMMARY = 140
MAX_VALUE_BYTES = 16
MAX_REASSEMBLY = 65539


# ---------------------------------------------------------------------------
# low-level helpers
# ---------------------------------------------------------------------------
def u8(data: bytes, offset: int) -> int:
    return data[offset] if 0 <= offset < len(data) else -1


def u16(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        return -1
    return data[offset] | (data[offset + 1] << 8)


def u24(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 3 > len(data):
        return -1
    return data[offset] | (data[offset + 1] << 8) | (data[offset + 2] << 16)


def u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        return -1
    return struct.unpack_from("<I", data, offset)[0]


def hex_bytes(data: bytes, limit: int = MAX_VALUE_BYTES) -> str:
    if not data:
        return ""
    shown = data[:limit]
    text = " ".join("%02X" % b for b in shown)
    if len(data) > limit:
        text += " ... (%d bytes)" % len(data)
    return text


def hex_dump(data: bytes, limit: int = 65536) -> str:
    """16 bytes per line: offset, hex, ASCII."""
    shown = data[:limit]
    lines = []
    for offset in range(0, len(shown), 16):
        chunk = shown[offset:offset + 16]
        hex_part = " ".join("%02X" % b for b in chunk)
        hex_part = hex_part.ljust(47)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append("%08X  %s  |%s|" % (offset, hex_part, ascii_part))
    if len(data) > limit:
        lines.append("... truncated at %d of %d bytes" % (limit, len(data)))
    return "\n".join(lines)


def parse_acl_header(payload: bytes) -> Optional[AclFragment]:
    if len(payload) < 4:
        return None
    word = u16(payload, 0)
    if word < 0:
        return None
    handle = word & 0x0FFF
    pb = (word >> 12) & 0x03
    bc = (word >> 14) & 0x03
    length = u16(payload, 2)
    if length < 0:
        return None
    return AclFragment(handle=handle, pb=pb, bc=bc, payload=payload[4:4 + length])


def parse_sco_header(payload: bytes) -> Optional[Tuple[int, int, int, bytes]]:
    if len(payload) < 3:
        return None
    word = u16(payload, 0)
    if word < 0:
        return None
    handle = word & 0x0FFF
    status = (word >> 12) & 0x03
    length = payload[2]
    return handle, status, length, payload[3:3 + length]


def parse_iso_header(payload: bytes):
    """HCI ISO data header per Core 5.4 Vol 4 Part E 5.4.5.

    w0: handle[11:0], pb[13:12], ts[14]
    w1: data_total_length[13:0]
    optional timestamp:u32 if ts=1
    if pb in (0, 2): packet_sequence_number:u16, then
        iso_sdu_length[11:0] + status[15:14]
    """
    if len(payload) < 4:
        return None
    word = u16(payload, 0)
    handle = word & 0x0FFF
    pb = (word >> 12) & 0x03
    ts_flag = (word >> 14) & 0x01
    total_length = u16(payload, 2) & 0x3FFF
    offset = 4
    timestamp = None
    if ts_flag:
        if len(payload) < offset + 4:
            return None
        timestamp = u32(payload, offset)
        offset += 4
    seq = -1
    sdu_len = total_length
    status = -1
    if pb in (0, 2):
        if len(payload) < offset + 4:
            return None
        seq = u16(payload, offset)
        w2 = u16(payload, offset + 2)
        sdu_len = w2 & 0x0FFF
        status = (w2 >> 14) & 0x03
        offset += 4
    data = payload[offset:offset + total_length]
    return handle, pb, ts_flag, seq, sdu_len, timestamp, status, data


ATT_HANDLE_OPCODES = {
    0x01, 0x04, 0x06, 0x08, 0x0A, 0x0C, 0x10, 0x12, 0x16,
    0x1B, 0x1D, 0x52, 0xD2,
}


def _att_handle(opcode: int, att: bytes) -> int:
    if opcode == 0x01:  # Error Response: request opcode, handle, error code
        return u16(att, 1)
    if opcode in ATT_HANDLE_OPCODES:
        return u16(att, 0)
    return -1


def _flag_names(mask: int, names: List[str]) -> str:
    if mask < 0:
        return ""
    return ",".join(name for bit, name in enumerate(names) if mask & (1 << bit)) or "none"


PAIRING_IO = ["DisplayOnly", "DisplayYesNo", "KeyboardOnly", "NoInputNoOutput", "KeyboardDisplay"]
PAIRING_OOB = ["Not present", "Present (legacy)", "Present (SC)"]
PAIRING_AUTH = [
    "Bonding", "MITM", "Secure Connection", "Keypress", "CT2",
]
INITIATOR_KEYS = ["EncKey", "IdKey", "SignKey", "LinkKey"]
RESPONDER_KEYS = ["EncKey", "IdKey", "SignKey", "LinkKey"]


# ---------------------------------------------------------------------------
# summaries shared by shallow and deep decoders
# ---------------------------------------------------------------------------
def _summary_command(opcode: int, params: bytes) -> str:
    name = tables.command_name(opcode)
    text = "%s 0x%04X" % (name, opcode)
    detail = ""
    if opcode == 0x0406 and len(params) >= 3:  # Disconnect
        detail = "handle=0x%04X reason=0x%02X" % (u16(params, 0), params[2])
    elif opcode == 0x2006 and len(params) >= 15:  # LE Set Advertising Parameters
        detail = "interval=%.2fms type=0x%02X" % (
            u16(params, 0) * 0.625 if u16(params, 0) >= 0 else 0,
            params[4],
        )
    elif opcode == 0x200A and len(params) >= 1:  # LE Set Advertising Enable
        detail = "enable=%d" % params[0]
    elif opcode == 0x200C and len(params) >= 2:  # LE Set Scan Enable
        detail = "enable=%d dup=%d" % (params[0], params[1])
    elif opcode == 0x200D and len(params) >= 18:  # LE Create Connection
        addr = ":".join("%02X" % b for b in reversed(params[6:12]))
        detail = "peer=%s type=%d" % (addr, params[5])
    elif opcode == 0x2013 and len(params) >= 8:  # LE Connection Update
        detail = "handle=0x%04X interval=%.2fms" % (
            u16(params, 0),
            u16(params, 2) * 1.25 if u16(params, 2) >= 0 else 0,
        )
    elif opcode == 0x2016 and len(params) >= 2:  # LE Read Remote Features
        detail = "handle=0x%04X" % u16(params, 0)
    elif opcode == 0x2019 and len(params) >= 2:  # LE Start Encryption
        detail = "handle=0x%04X" % u16(params, 0)
    elif opcode == 0x2022 and len(params) >= 6:  # LE Set Data Length
        detail = "handle=0x%04X octets=%d time=%dus" % (
            u16(params, 0), u16(params, 2), u16(params, 4),
        )
    elif opcode in (0x2008, 0x2009) and len(params) >= 1:  # adv / scan response data
        detail = "len=%d" % params[0]
    if detail:
        text += " " + detail
    return text[:MAX_SUMMARY]


def _summary_event(code: int, params: bytes) -> Tuple[str, int, int]:
    """Return (summary, status, handle) for an HCI event body."""
    name = tables.event_name(code)
    status = NO_STATUS
    handle = NO_HANDLE
    detail = ""
    if code == 0x0E and len(params) >= 3:  # Command Complete
        opcode = u16(params, 1)
        status = params[3] if len(params) >= 4 else NO_STATUS
        detail = "%s status=0x%02X" % (tables.command_name(opcode), status if status >= 0 else 0)
        name = "Command Complete"
    elif code == 0x0F and len(params) >= 3:  # Command Status
        status = params[0]
        opcode = u16(params, 2)
        detail = "%s status=0x%02X" % (tables.command_name(opcode), status)
        name = "Command Status"
    elif code in (0x03, 0x05, 0x08, 0x0C, 0x23, 0x2C, 0x3E) and len(params) >= 3:
        if code == 0x3E:
            sub = params[0]
            sub_name = tables.le_subevent_name(sub)
            body = params[1:]
            if sub in (0x01, 0x0A, 0x29) and len(body) >= 3:
                status = body[0]
                handle = u16(body, 1)
                detail = "%s status=0x%02X handle=0x%04X" % (
                    sub_name, status, handle,
                )
                if len(body) >= 11:
                    detail += " addr=%s" % ":".join(
                        "%02X" % b for b in reversed(body[5:11]))
            elif sub == 0x03 and len(body) >= 3:
                status = body[0]
                handle = u16(body, 1)
                detail = "%s status=0x%02X handle=0x%04X" % (
                    sub_name, status, handle,
                )
            elif sub == 0x04 and len(body) >= 3:
                status = body[0]
                handle = u16(body, 1)
                detail = "%s status=0x%02X handle=0x%04X" % (
                    sub_name, status, handle,
                )
            elif sub == 0x02 and len(body) >= 1:  # Advertising Report
                detail = "%s reports=%d" % (sub_name, body[0])
                if len(body) >= 9:
                    detail += " addr=%s" % ":".join(
                        "%02X" % b for b in reversed(body[3:9]))
            elif sub == 0x0D and len(body) >= 1:  # Extended Advertising Report
                detail = "%s reports=%d" % (sub_name, body[0])
            else:
                detail = sub_name
            name = "LE Meta"
        elif code == 0x03 and len(params) >= 3:  # Connection Complete
            status = params[0]
            handle = u16(params, 1)
            detail = "status=0x%02X handle=0x%04X" % (status, handle)
            if len(params) >= 9:
                detail += " addr=%s" % ":".join(
                    "%02X" % b for b in reversed(params[3:9]))
        elif code == 0x05 and len(params) >= 3:  # Disconnection Complete
            status = params[0]
            handle = u16(params, 1)
            reason = params[3] if len(params) >= 4 else -1
            detail = "status=0x%02X handle=0x%04X reason=0x%02X" % (
                status, handle, reason if reason >= 0 else 0,
            )
        elif code == 0x08 and len(params) >= 3:  # Encryption Change
            status = params[0]
            handle = u16(params, 1)
            detail = "status=0x%02X handle=0x%04X" % (status, handle)
        else:
            handle = u16(params, 1)
            detail = "handle=0x%04X" % handle
    text = ("%s %s" % (name, detail)).strip()
    return text[:MAX_SUMMARY], status, handle


# ---------------------------------------------------------------------------
# ATT / SMP / L2CAP decoding
# ---------------------------------------------------------------------------
def _att_fields(opcode: int, att: bytes) -> Tuple[Tuple[str, str], ...]:
    fields: List[Tuple[str, str]] = []
    if opcode == 0x01 and len(att) >= 4:  # Error Response
        fields.append(("Request Opcode", "0x%02X (%s)" % (att[0], tables.att_name(att[0]))))
        fields.append(("Attribute Handle", "0x%04X" % u16(att, 1)))
        fields.append(("Error Code", "0x%02X (%s)" % (att[3], tables.att_error_name(att[3]))))
    elif opcode == 0x02 and len(att) >= 2:
        fields.append(("Client Rx MTU", str(u16(att, 0))))
    elif opcode == 0x03 and len(att) >= 2:
        fields.append(("Server Rx MTU", str(u16(att, 0))))
    elif opcode in (0x04, 0x06, 0x08, 0x10) and len(att) >= 4:
        fields.append(("Start Handle", "0x%04X" % u16(att, 0)))
        fields.append(("End Handle", "0x%04X" % u16(att, 2)))
        if len(att) >= 6:
            fields.append(("Attribute Type", "0x%04X" % u16(att, 4)))
        if opcode == 0x06 and len(att) > 6:
            fields.append(("Attribute Value", hex_bytes(att[6:])))
    elif opcode in (0x05, 0x09, 0x11) and len(att) >= 1:
        fields.append(("Length", str(att[0])))
        fields.append(("Data", hex_bytes(att[1:])))
    elif opcode in (0x0A, 0x0C) and len(att) >= 2:
        fields.append(("Attribute Handle", "0x%04X" % u16(att, 0)))
        if opcode == 0x0C and len(att) >= 4:
            fields.append(("Offset", str(u16(att, 2))))
    elif opcode in (0x0B, 0x0D) and att:
        fields.append(("Value", hex_bytes(att)))
    elif opcode in (0x0E,):
        handles = [u16(att, i) for i in range(0, len(att) - 1, 2)]
        fields.append(("Handles", ", ".join("0x%04X" % h for h in handles)))
    elif opcode == 0x0F:
        fields.append(("Values", hex_bytes(att)))
    elif opcode in (0x12, 0x52, 0xD2) and len(att) >= 2:
        fields.append(("Attribute Handle", "0x%04X" % u16(att, 0)))
        fields.append(("Value", hex_bytes(att[2:])))
    elif opcode == 0x13:
        pass
    elif opcode == 0x16 and len(att) >= 4:
        fields.append(("Attribute Handle", "0x%04X" % u16(att, 0)))
        fields.append(("Value Offset", str(u16(att, 2))))
        fields.append(("Part Value", hex_bytes(att[4:])))
    elif opcode == 0x17 and len(att) >= 4:
        fields.append(("Attribute Handle", "0x%04X" % u16(att, 0)))
        fields.append(("Value Offset", str(u16(att, 2))))
        fields.append(("Part Value", hex_bytes(att[4:])))
    elif opcode == 0x18 and len(att) >= 1:
        fields.append(("Flags", "0x%02X (%s)" % (att[0], "cancel" if att[0] == 0 else "write")))
    elif opcode in (0x1B, 0x1D) and len(att) >= 2:
        fields.append(("Attribute Handle", "0x%04X" % u16(att, 0)))
        fields.append(("Value", hex_bytes(att[2:])))
    else:
        if att:
            fields.append(("Data", hex_bytes(att)))
    return tuple(fields)


def _smp_fields(opcode: int, smp: bytes) -> Tuple[Tuple[str, str], ...]:
    fields: List[Tuple[str, str]] = []
    if opcode in (0x01, 0x02) and len(smp) >= 6:
        fields.append(("IO Capability", "%d (%s)" % (smp[0], PAIRING_IO[smp[0]] if smp[0] < len(PAIRING_IO) else "?")))
        fields.append(("OOB Data", "%d (%s)" % (smp[1], PAIRING_OOB[smp[1]] if smp[1] < len(PAIRING_OOB) else "?")))
        fields.append(("Auth Requirements", "0x%02X (%s)" % (smp[2], _flag_names(smp[2], PAIRING_AUTH))))
        fields.append(("Max Encryption Key Size", str(smp[3])))
        fields.append(("Initiator Key Dist", "0x%02X (%s)" % (smp[4], _flag_names(smp[4], INITIATOR_KEYS))))
        fields.append(("Responder Key Dist", "0x%02X (%s)" % (smp[5], _flag_names(smp[5], RESPONDER_KEYS))))
    elif opcode == 0x05 and len(smp) >= 1:
        fields.append(("Reason", "0x%02X (%s)" % (smp[0], tables.smp_error_name(smp[0]))))
    elif opcode == 0x0B and len(smp) >= 1:
        fields.append(("Auth Requirements", "0x%02X (%s)" % (smp[0], _flag_names(smp[0], PAIRING_AUTH))))
    elif opcode == 0x0C:
        fields.append(("Public Key", hex_bytes(smp, 32)))
    elif opcode == 0x0D:
        fields.append(("DHKey Check", hex_bytes(smp, 16)))
    elif opcode == 0x09 and len(smp) >= 7:
        fields.append(("Address Type", str(smp[0])))
        fields.append(("Address", ":".join("%02X" % b for b in reversed(smp[1:7]))))
    elif smp:
        fields.append(("Data", hex_bytes(smp)))
    return tuple(fields)


def _signaling_fields(code: int, data: bytes) -> Tuple[Tuple[str, str], ...]:
    fields: List[Tuple[str, str]] = []
    if code == 0x01 and len(data) >= 2:  # Command Reject
        reason = u16(data, 0)
        fields.append(("Reason", "0x%04X (%s)" % (
            reason, tables.L2CAP_REJECT_REASONS.get(reason, "?"))))
    elif code == 0x02 and len(data) >= 4:  # Connection Request
        psm = u16(data, 0)
        fields.append(("PSM", "%s (0x%04X)" % (tables.psm_name(psm), psm)))
        fields.append(("Source CID", "0x%04X" % u16(data, 2)))
    elif code == 0x03 and len(data) >= 8:  # Connection Response
        fields.append(("Destination CID", "0x%04X" % u16(data, 0)))
        fields.append(("Source CID", "0x%04X" % u16(data, 2)))
        result = u16(data, 4)
        fields.append(("Result", "0x%04X (%s)" % (
            result, tables.L2CAP_RESULTS.get(result, "?"))))
        status = u16(data, 6)
        fields.append(("Status", "0x%04X (%s)" % (
            status, tables.L2CAP_STATUS.get(status, "?"))))
    elif code == 0x04 and len(data) >= 4:  # Configure Request
        fields.append(("Destination CID", "0x%04X" % u16(data, 0)))
        fields.append(("Flags", "0x%04X" % u16(data, 2)))
        if len(data) > 4:
            fields.append(("Options", hex_bytes(data[4:])))
    elif code == 0x05 and len(data) >= 6:  # Configure Response
        fields.append(("Source CID", "0x%04X" % u16(data, 0)))
        fields.append(("Flags", "0x%04X" % u16(data, 2)))
        result = u16(data, 4)
        fields.append(("Result", "0x%04X (%s)" % (
            result, tables.L2CAP_CONF_RESULTS.get(result, "?"))))
        if len(data) > 6:
            fields.append(("Options", hex_bytes(data[6:])))
    elif code in (0x06, 0x07) and len(data) >= 4:  # Disconnection
        fields.append(("Destination CID", "0x%04X" % u16(data, 0)))
        fields.append(("Source CID", "0x%04X" % u16(data, 2)))
    elif code == 0x0A and len(data) >= 2:  # Information Request
        info = u16(data, 0)
        fields.append(("Info Type", "0x%04X%s" % (
            info, " (Extended Features)" if info == 0x0002 else "")))
    elif code == 0x0B and len(data) >= 4:
        fields.append(("Info Type", "0x%04X" % u16(data, 0)))
        fields.append(("Result", "0x%04X" % u16(data, 2)))
        if len(data) > 4:
            fields.append(("Data", hex_bytes(data[4:])))
    elif code == 0x12 and len(data) >= 8:  # Connection Parameter Update Request
        fields.append(("Interval Min", "%.2f ms" % (u16(data, 0) * 1.25)))
        fields.append(("Interval Max", "%.2f ms" % (u16(data, 2) * 1.25)))
        fields.append(("Latency", str(u16(data, 4))))
        fields.append(("Timeout", "%d ms" % (u16(data, 6) * 10)))
    elif code == 0x13 and len(data) >= 2:  # Connection Parameter Update Response
        fields.append(("Result", "0x%04X" % u16(data, 0)))
    elif code == 0x14 and len(data) >= 10:  # LE Credit Based Connection Request
        fields.append(("LE PSM", "%s (0x%04X)" % (
            tables.psm_name(u16(data, 0)), u16(data, 0))))
        fields.append(("Source CID", "0x%04X" % u16(data, 2)))
        fields.append(("MTU", str(u16(data, 4))))
        fields.append(("MPS", str(u16(data, 6))))
        fields.append(("Initial Credits", str(u16(data, 8))))
    elif code == 0x15 and len(data) >= 10:  # LE Credit Based Connection Response
        fields.append(("Destination CID", "0x%04X" % u16(data, 0)))
        fields.append(("MTU", str(u16(data, 2))))
        fields.append(("MPS", str(u16(data, 4))))
        fields.append(("Initial Credits", str(u16(data, 6))))
        result = u16(data, 8)
        fields.append(("Result", "0x%04X (%s)" % (
            result, tables.L2CAP_LE_RESULTS.get(result, "?"))))
    elif code == 0x16 and len(data) >= 4:  # LE Flow Control Credit
        fields.append(("CID", "0x%04X" % u16(data, 0)))
        fields.append(("Credits", str(u16(data, 2))))
    elif code == 0x17 and len(data) >= 10:  # Credit Based Connection Request
        fields.append(("SPSM", "%s (0x%04X)" % (
            tables.psm_name(u16(data, 0)), u16(data, 0))))
        fields.append(("MTU", str(u16(data, 2))))
        fields.append(("MPS", str(u16(data, 4))))
        fields.append(("Initial Credits", str(u16(data, 6))))
        fields.append(("Source CID", "0x%04X" % u16(data, 8)))
    elif code == 0x18 and len(data) >= 10:  # Credit Based Connection Response
        fields.append(("MTU", str(u16(data, 0))))
        fields.append(("MPS", str(u16(data, 2))))
        fields.append(("Initial Credits", str(u16(data, 4))))
        result = u16(data, 6)
        fields.append(("Result", "0x%04X" % result))
        fields.append(("Destination CID", "0x%04X" % u16(data, 8)))
    elif code == 0x19 and len(data) >= 6:  # Credit Based Reconfigure Request
        fields.append(("MTU", str(u16(data, 0))))
        fields.append(("MPS", str(u16(data, 2))))
        fields.append(("Destination CID", "0x%04X" % u16(data, 4)))
    elif code == 0x1A and len(data) >= 2:
        fields.append(("Result", "0x%04X" % u16(data, 0)))
    elif data:
        fields.append(("Data", hex_bytes(data)))
    return tuple(fields)


def _cid_name(cid: int) -> str:
    if cid == 0x0001:
        return "BR/EDR signaling"
    if cid == 0x0004:
        return "ATT"
    if cid == 0x0005:
        return "LE signaling"
    if cid in (0x0006, 0x0007):
        return "SMP"
    if cid == 0x0003:
        return "previously used (AMP)"
    if cid == 0x003F:
        return "previously used (AMP test)"
    if cid in tables.PSM_NAMES:
        return tables.PSM_NAMES[cid]
    return "dynamic"


def _l2cap_layer(cid: int, payload: bytes) -> LayerNode:
    children: List[LayerNode] = []
    if cid == 0x0004 and payload:
        opcode = payload[0]
        info = inspect_att(payload)
        fields = _att_fields(opcode, payload[1:])
        if info is not None:
            if info.uuids:
                fields += (("UUIDs", info.uuid_text),)
            if len(info.handles) > 1:
                fields += (("GATT Handles", ", ".join(
                    "0x%04X" % h for h in info.handles)),)
        children.append(LayerNode(
            "ATT %s (0x%02X)" % (tables.att_name(opcode), opcode),
            fields,
        ))
    elif cid in (0x0006, 0x0007) and payload:
        opcode = payload[0]
        children.append(LayerNode(
            "SMP %s (0x%02X)" % (tables.smp_name(opcode), opcode),
            _smp_fields(opcode, payload[1:]),
        ))
    elif cid in (0x0001, 0x0005) and len(payload) >= 4:
        code = payload[0]
        identifier = payload[1]
        length = u16(payload, 2)
        children.append(LayerNode(
            "L2CAP Signaling %s (0x%02X)" % (tables.signaling_name(code), code),
            (("Identifier", str(identifier)), ("Length", str(length)))
            + _signaling_fields(code, payload[4:4 + length]),
        ))
    elif payload:
        children.append(LayerNode("Payload", (("Data", hex_bytes(payload)),)))
    return LayerNode(
        "L2CAP",
        (("Length", str(len(payload))), ("CID", "0x%04X (%s)" % (cid, _cid_name(cid)))),
        tuple(children),
    )


# ---------------------------------------------------------------------------
# shallow decoder (indexing)
# ---------------------------------------------------------------------------
class ShallowDecoder:
    """Index-time decoder: fast, tolerant, stateful only for CID->PSM."""

    def __init__(self) -> None:
        # channel id -> PSM, learned from L2CAP connection requests/responses
        self._psm_by_cid: Dict[int, int] = {}
        # GATT discovery state learned within one capture (shallow, per
        # capture): characteristic value handle -> UUID16, service handle
        # ranges -> UUID16.
        self._uuid16_by_handle: Dict[int, int] = {}
        self._service_ranges: List[Tuple[int, int, int]] = []

    def analyze(self, packet_type: int, payload: bytes) -> RecordFacts:
        try:
            if packet_type == PacketType.COMMAND:
                return self._command(payload)
            if packet_type == PacketType.EVENT:
                return self._event(payload)
            if packet_type == PacketType.ACL:
                return self._acl(payload)
            if packet_type == PacketType.SCO:
                return self._sco(payload)
            if packet_type == PacketType.ISO:
                return self._iso(payload)
        except Exception:
            pass
        return RecordFacts(
            category=PacketCategory.UNKNOWN,
            summary="HCI 0x%02X len=%d" % (packet_type, len(payload)),
        )

    # -- commands ------------------------------------------------------
    def _command(self, payload: bytes) -> RecordFacts:
        if len(payload) < 3:
            return RecordFacts(PacketCategory.UNKNOWN, summary="HCI Command truncated")
        opcode = u16(payload, 0)
        plen = payload[2]
        params = payload[3:3 + plen]
        summary = _summary_command(opcode, params)
        category = PacketCategory.COMMAND
        return RecordFacts(
            category=category,
            subtype=opcode,
            subtype_name=tables.command_name(opcode),
            status=NO_STATUS,
            summary=summary,
        )

    # -- events --------------------------------------------------------
    def _event(self, payload: bytes) -> RecordFacts:
        if len(payload) < 2:
            return RecordFacts(PacketCategory.UNKNOWN, summary="HCI Event truncated")
        code = payload[0]
        plen = payload[1]
        params = payload[2:2 + plen]
        summary, status, handle = _summary_event(code, params)
        category = (PacketCategory.VENDOR if code == 0xFF
                    else PacketCategory.EVENT)
        return RecordFacts(
            category=category,
            subtype=code,
            subtype_name=tables.event_name(code),
            status=status,
            handle=handle,
            summary=summary,
        )

    # -- ACL / L2CAP ---------------------------------------------------
    def _acl(self, payload: bytes) -> RecordFacts:
        frag = parse_acl_header(payload)
        if frag is None:
            return RecordFacts(PacketCategory.UNKNOWN, summary="ACL truncated")
        psm = None
        cid = NO_CID
        category = PacketCategory.ACL_OTHER
        summary = ""
        if frag.is_first and len(frag.payload) >= 4:
            l2_len = u16(frag.payload, 0)
            cid = u16(frag.payload, 2)
            l2 = frag.payload[4:]
            if cid in (0x0001, 0x0005) and len(l2) >= 4:
                self._learn_signaling(l2)
            if cid == 0x0004:
                category = PacketCategory.ACL_ATT
                if l2:
                    opcode = l2[0]
                    info = inspect_att(l2)
                    att_handle = info.att_handle if info is not None else -1
                    uuid16 = info.first_uuid_short if info is not None else -1
                    if info is not None:
                        for value_handle, uuid in info.declarations:
                            if uuid.is_16:
                                self._uuid16_by_handle[value_handle] = uuid.short
                        for start, end, uuid in info.services:
                            if uuid.is_16:
                                self._service_ranges.append((start, end, uuid.short))
                    if att_handle < 0:
                        att_handle = _att_handle(opcode, l2[1:])
                    service_uuid16 = -1
                    if att_handle >= 0:
                        for start, end, svc_uuid in reversed(self._service_ranges):
                            if start <= att_handle <= end:
                                service_uuid16 = svc_uuid
                                break
                    if uuid16 < 0 and att_handle >= 0:
                        uuid16 = self._uuid16_by_handle.get(att_handle, -1)
                        if uuid16 < 0:
                            uuid16 = service_uuid16
                    handle_text = (" handle=0x%04X" % att_handle) if att_handle >= 0 else ""
                    summary = "ATT %s%s len=%d" % (
                        tables.att_name(opcode), handle_text, l2_len,
                    )
                    if info is not None and info.uuids:
                        summary += " uuid=%s" % info.uuids[0].label
                    elif uuid16 >= 0:
                        summary += " uuid=0x%04X" % uuid16
                    if service_uuid16 >= 0 and service_uuid16 != uuid16:
                        summary += " svc=0x%04X" % service_uuid16
                    if opcode == 0x01 and info is not None and info.value:
                        summary += " error=0x%02X" % info.value[0]
                        status = info.value[0]
                    else:
                        status = NO_STATUS
                    return RecordFacts(
                        category=category, subtype=opcode,
                        subtype_name=tables.att_name(opcode), status=status,
                        handle=frag.handle, att_handle=att_handle,
                        uuid16=uuid16, service_uuid16=service_uuid16,
                        cid=cid, summary=summary[:MAX_SUMMARY],
                    )
                summary = "ATT fragment len=%d" % l2_len
                return RecordFacts(category=category, handle=frag.handle,
                                   cid=cid, summary=summary)
            if cid in (0x0006, 0x0007):
                category = PacketCategory.ACL_SMP
                if l2:
                    opcode = l2[0]
                    summary = "SMP %s len=%d" % (tables.smp_name(opcode), l2_len)
                    status = l2[1] if opcode == 0x05 and len(l2) >= 2 else NO_STATUS
                    return RecordFacts(
                        category=category, subtype=opcode,
                        subtype_name=tables.smp_name(opcode), status=status,
                        handle=frag.handle, cid=cid, summary=summary[:MAX_SUMMARY],
                    )
                summary = "SMP fragment len=%d" % l2_len
                return RecordFacts(category=category, handle=frag.handle,
                                   cid=cid, summary=summary)
            if cid in (0x0001, 0x0005):
                category = PacketCategory.ACL_L2CAP_SIGNALING
                if len(l2) >= 4:
                    code = l2[0]
                    identifier = l2[1]
                    sig_len = u16(l2, 2)
                    summary = "L2CAP %s id=%d len=%d" % (
                        tables.signaling_name(code), identifier, sig_len,
                    )
                    if code == 0x02 and len(l2) >= 8:
                        psm = u16(l2, 4)
                        summary += " psm=%s" % tables.psm_name(psm)
                    return RecordFacts(
                        category=category, subtype=code,
                        subtype_name=tables.signaling_name(code),
                        handle=frag.handle, cid=cid, summary=summary[:MAX_SUMMARY],
                    )
                summary = "L2CAP signaling fragment len=%d" % l2_len
                return RecordFacts(category=category, handle=frag.handle,
                                   cid=cid, summary=summary)
            psm = self._psm_by_cid.get(cid)
            if psm == 0x0001:
                category = PacketCategory.ACL_SDP
            elif psm == 0x0003:
                category = PacketCategory.ACL_RFCOMM
            summary = "ACL cid=0x%04X%s len=%d" % (
                cid, (" psm=%s" % tables.psm_name(psm)) if psm is not None else "", l2_len,
            )
            return RecordFacts(
                category=category, handle=frag.handle, cid=cid,
                summary=summary[:MAX_SUMMARY],
            )
        if frag.is_continuation:
            summary = "ACL continuation handle=0x%04X len=%d" % (frag.handle, len(frag.payload))
        elif frag.is_first:
            summary = "ACL first handle=0x%04X len=%d" % (frag.handle, len(frag.payload))
        else:
            summary = "ACL reserved-PB handle=0x%04X len=%d" % (frag.handle, len(frag.payload))
        return RecordFacts(
            category=PacketCategory.ACL_OTHER,
            handle=frag.handle,
            summary=summary,
        )

    def _learn_signaling(self, sig: bytes) -> None:
        code = sig[0]
        if len(sig) < 4:
            return
        length = u16(sig, 2)
        data = sig[4:4 + length]
        if code == 0x02 and len(data) >= 4:  # Connection Request
            psm = u16(data, 0)
            scid = u16(data, 2)
            self._psm_by_cid[scid] = psm
        elif code == 0x03 and len(data) >= 8:  # Connection Response
            dcid = u16(data, 0)
            scid = u16(data, 2)
            psm = self._psm_by_cid.get(scid)
            if psm is not None:
                self._psm_by_cid[dcid] = psm
        elif code == 0x14 and len(data) >= 4:  # LE credit based request
            psm = u16(data, 0)
            scid = u16(data, 2)
            self._psm_by_cid[scid] = psm
        elif code == 0x15 and len(data) >= 8:  # LE credit based response
            dcid = u16(data, 0)
            psm = self._psm_by_cid.get(dcid)
            if psm is not None:
                self._psm_by_cid[dcid] = psm
        elif code == 0x17 and len(data) >= 10:  # Credit based request (SPSM)
            psm = u16(data, 0)
            scid = u16(data, 8)
            self._psm_by_cid[scid] = psm
        elif code == 0x18 and len(data) >= 10:  # Credit based response (DCID at 8)
            dcid = u16(data, 8)
            psm = self._psm_by_cid.get(dcid)
            if psm is not None:
                self._psm_by_cid[dcid] = psm
        elif code in (0x06, 0x07) and len(data) >= 4:  # disconnect
            self._psm_by_cid.pop(u16(data, 0), None)
            self._psm_by_cid.pop(u16(data, 2), None)

    # -- SCO / ISO -----------------------------------------------------
    def _sco(self, payload: bytes) -> RecordFacts:
        parsed = parse_sco_header(payload)
        if parsed is None:
            return RecordFacts(PacketCategory.UNKNOWN, summary="SCO truncated")
        handle, _status, _length, data = parsed
        return RecordFacts(
            category=PacketCategory.SCO,
            handle=handle,
            summary="SCO handle=0x%04X len=%d" % (handle, len(data)),
        )

    def _iso(self, payload: bytes) -> RecordFacts:
        parsed = parse_iso_header(payload)
        if parsed is None:
            return RecordFacts(PacketCategory.UNKNOWN, summary="ISO truncated")
        handle, _pb, _ts, seq, sdu_len, _timestamp, _status, data = parsed
        seq_text = (" seq=%d" % seq) if seq >= 0 else ""
        return RecordFacts(
            category=PacketCategory.ISO,
            handle=handle,
            summary="ISO handle=0x%04X%s len=%d" % (handle, seq_text, len(data)),
        )


# ---------------------------------------------------------------------------
# deep decoder (detail view)
# ---------------------------------------------------------------------------
class ProtocolDecoder:
    def decode(
        self,
        packet_type: int,
        payload: bytes,
        l2cap_bytes: Optional[bytes] = None,
        fragment_start: int = -1,
        fragment_end: int = -1,
    ) -> DecodedPacket:
        if packet_type == PacketType.COMMAND:
            return self._command(payload)
        if packet_type == PacketType.EVENT:
            return self._event(payload)
        if packet_type == PacketType.ACL:
            return self._acl(payload, l2cap_bytes, fragment_start, fragment_end)
        if packet_type == PacketType.SCO:
            return self._sco(payload)
        if packet_type == PacketType.ISO:
            return self._iso(payload)
        return DecodedPacket(
            packet_type=packet_type,
            summary="HCI 0x%02X len=%d" % (packet_type, len(payload)),
            layers=(LayerNode("HCI", (("Type", "0x%02X" % packet_type),
                                      ("Length", str(len(payload))),
                                      ("Data", hex_bytes(payload)))),),
        )

    # -- command -------------------------------------------------------
    def _command(self, payload: bytes) -> DecodedPacket:
        if len(payload) < 3:
            return DecodedPacket(
                packet_type=PacketType.COMMAND,
                summary="HCI Command truncated",
                layers=(LayerNode("HCI Command", (("Error", "truncated header"),)),),
            )
        opcode = u16(payload, 0)
        plen = payload[2]
        params = payload[3:3 + plen]
        ogf, ocf = tables.split_opcode(opcode)
        name = tables.command_name(opcode)
        layer = LayerNode(
            "HCI Command",
            (
                ("Opcode", "0x%04X (%s)" % (opcode, name)),
                ("OGF", "0x%02X (%s)" % (ogf, tables.ogf_name(ogf))),
                ("OCF", "0x%03X" % ocf),
                ("Parameter Length", "%d%s" % (plen, " (truncated)" if len(params) < plen else "")),
            ),
            (LayerNode("Parameters", self._command_params(opcode, params)),),
        )
        return DecodedPacket(
            packet_type=PacketType.COMMAND,
            summary=_summary_command(opcode, params),
            layers=(layer,),
            opcode=opcode,
            command=HciCommand(opcode=opcode, ogf=ogf, ocf=ocf, name=name, params=params),
        )

    def _command_params(self, opcode: int, params: bytes) -> Tuple[Tuple[str, str], ...]:
        fields: List[Tuple[str, str]] = []
        if opcode == 0x0406 and len(params) >= 3:
            fields.append(("Connection Handle", "0x%04X" % u16(params, 0)))
            fields.append(("Reason", "0x%02X (%s)" % (params[2], tables.status_name(params[2]))))
        elif opcode == 0x2006 and len(params) >= 15:
            fields.append(("Interval Min", "%.2f ms" % (u16(params, 0) * 0.625)))
            fields.append(("Interval Max", "%.2f ms" % (u16(params, 2) * 0.625)))
            fields.append(("Advertising Type", "0x%02X" % params[4]))
            fields.append(("Own Address Type", str(params[5])))
            fields.append(("Peer Address Type", str(params[6])))
            fields.append(("Peer Address", ":".join("%02X" % b for b in reversed(params[7:13]))))
            fields.append(("Channel Map", "0x%02X" % params[13]))
            fields.append(("Filter Policy", "0x%02X" % params[14]))
        elif opcode == 0x200A and len(params) >= 1:
            fields.append(("Advertising Enable", str(params[0])))
        elif opcode == 0x200C and len(params) >= 2:
            fields.append(("Scan Enable", str(params[0])))
            fields.append(("Filter Duplicates", str(params[1])))
        elif opcode == 0x200D and len(params) >= 18:
            fields.append(("Scan Interval", "%.2f ms" % (u16(params, 0) * 0.625)))
            fields.append(("Scan Window", "%.2f ms" % (u16(params, 2) * 0.625)))
            fields.append(("Initiator Filter Policy", str(params[4])))
            fields.append(("Peer Address Type", str(params[5])))
            fields.append(("Peer Address", ":".join("%02X" % b for b in reversed(params[6:12]))))
            fields.append(("Own Address Type", str(params[12])))
            fields.append(("Interval Min", "%.2f ms" % (u16(params, 13) * 1.25)))
            fields.append(("Interval Max", "%.2f ms" % (u16(params, 15) * 1.25)))
        elif opcode == 0x2013 and len(params) >= 8:
            fields.append(("Connection Handle", "0x%04X" % u16(params, 0)))
            fields.append(("Interval Min", "%.2f ms" % (u16(params, 2) * 1.25)))
            fields.append(("Interval Max", "%.2f ms" % (u16(params, 4) * 1.25)))
            fields.append(("Latency", str(u16(params, 6))))
        elif opcode == 0x2022 and len(params) >= 6:
            fields.append(("Connection Handle", "0x%04X" % u16(params, 0)))
            fields.append(("Tx Octets", str(u16(params, 2))))
            fields.append(("Tx Time", "%d us" % u16(params, 4)))
        elif opcode in (0x2008, 0x2009) and len(params) >= 1:
            fields.append(("Advertising Data Length", str(params[0])))
            fields.append(("Advertising Data", hex_bytes(params[1:], 31)))
        elif opcode == 0x2016 and len(params) >= 2:
            fields.append(("Connection Handle", "0x%04X" % u16(params, 0)))
        elif opcode == 0x2019 and len(params) >= 2:
            fields.append(("Connection Handle", "0x%04X" % u16(params, 0)))
        if not fields:
            fields.append(("Parameters", hex_bytes(params, 32)))
        return tuple(fields)

    # -- event ---------------------------------------------------------
    def _event(self, payload: bytes) -> DecodedPacket:
        if len(payload) < 2:
            return DecodedPacket(
                packet_type=PacketType.EVENT,
                summary="HCI Event truncated",
                layers=(LayerNode("HCI Event", (("Error", "truncated header"),)),),
            )
        code = payload[0]
        plen = payload[1]
        params = payload[2:2 + plen]
        name = tables.event_name(code)
        summary, status, handle = _summary_event(code, params)
        fields: List[Tuple[str, str]] = [
            ("Event Code", "0x%02X (%s)" % (code, name)),
            ("Parameter Length", "%d%s" % (plen, " (truncated)" if len(params) < plen else "")),
        ]
        children: List[LayerNode] = []
        if code == 0x0E and len(params) >= 3:
            opcode = u16(params, 1)
            ret = params[3:]
            extra = tables.parse_command_complete_returns(
                opcode, ret[1:] if ret else b"")
            children.append(LayerNode(
                "Command Complete",
                (
                    ("Num HCI Command Packets", str(params[0])),
                    ("Command Opcode", "0x%04X (%s)" % (opcode, tables.command_name(opcode))),
                    ("Status", "0x%02X (%s)" % (ret[0], tables.status_name(ret[0]))) if ret else ("Status", "-"),
                ) + extra + (
                    ("Return Parameters", hex_bytes(ret[1:] if ret else b"")),
                ),
            ))
        elif code == 0x0F and len(params) >= 3:
            opcode = u16(params, 2)
            children.append(LayerNode(
                "Command Status",
                (
                    ("Status", "0x%02X (%s)" % (params[0], tables.status_name(params[0]))),
                    ("Num HCI Command Packets", str(params[1])),
                    ("Command Opcode", "0x%04X (%s)" % (opcode, tables.command_name(opcode))),
                ),
            ))
        elif code == 0x03 and len(params) >= 11:  # Connection Complete
            children.append(LayerNode(
                "Connection Complete Parameters",
                (
                    ("Status", "0x%02X (%s)" % (params[0], tables.status_name(params[0]))),
                    ("Connection Handle", "0x%04X" % u16(params, 1)),
                    ("BD_ADDR", ":".join("%02X" % b for b in reversed(params[3:9]))),
                    ("Link Type", str(params[9]) if len(params) > 9 else "-"),
                    ("Encryption Enabled", str(params[10]) if len(params) > 10 else "-"),
                ),
            ))
        elif code == 0x04 and len(params) >= 10:  # Connection Request
            children.append(LayerNode(
                "Connection Request Parameters",
                (
                    ("BD_ADDR", ":".join("%02X" % b for b in reversed(params[0:6]))),
                    ("Class of Device", "0x%06X" % u24(params, 6)),
                    ("Link Type", str(params[9]) if len(params) > 9 else "-"),
                ),
            ))
        elif code == 0x05 and len(params) >= 4:  # Disconnection Complete
            children.append(LayerNode(
                "Disconnection Complete Parameters",
                (
                    ("Status", "0x%02X (%s)" % (params[0], tables.status_name(params[0]))),
                    ("Connection Handle", "0x%04X" % u16(params, 1)),
                    ("Reason", "0x%02X (%s)" % (params[3], tables.status_name(params[3]))),
                ),
            ))
        elif code == 0x3E and params:
            sub = params[0]
            body = params[1:]
            sub_name = tables.le_subevent_name(sub)
            sub_fields: List[Tuple[str, str]] = []
            sub_children: List[LayerNode] = []
            if sub in (0x01, 0x0A, 0x29) and len(body) >= 10:
                sub_fields = [
                    ("Status", "0x%02X (%s)" % (body[0], tables.status_name(body[0]))),
                    ("Connection Handle", "0x%04X" % u16(body, 1)),
                    ("Role", {0: "Central", 1: "Peripheral"}.get(body[3], str(body[3]))),
                    ("Peer Address Type", str(body[4])),
                    ("Peer Address", ":".join("%02X" % b for b in reversed(body[5:11]))),
                ]
                if len(body) >= 15:
                    sub_fields += [
                        ("Interval", "%.2f ms" % (u16(body, 11) * 1.25)),
                        ("Latency", str(u16(body, 13))),
                        ("Timeout", "%d ms" % (u16(body, 15) * 10)) if len(body) >= 17 else ("Timeout", "-"),
                    ]
            elif sub == 0x02 and body:  # Advertising Report
                sub_fields = [("Num Reports", str(body[0]))]
                offset = 1
                index = 0
                while offset + 9 <= len(body) and index < body[0]:
                    event_type = body[offset]
                    addr_type = body[offset + 1]
                    addr = ":".join("%02X" % b for b in reversed(body[offset + 2:offset + 8]))
                    data_len = body[offset + 8]
                    data = body[offset + 9:offset + 9 + data_len]
                    rssi = body[offset + 9 + data_len] if offset + 9 + data_len < len(body) else -128
                    sub_children.append(LayerNode(
                        "Report %d" % (index + 1),
                        (
                            ("Event Type", "0x%02X" % event_type),
                            ("Address Type", str(addr_type)),
                            ("Address", addr),
                            ("Data Length", str(data_len)),
                            ("Data", hex_bytes(data, 31)),
                            ("RSSI", "%d dBm" % (rssi - 256 if rssi > 127 else rssi)),
                        ),
                    ))
                    offset += 9 + data_len
                    index += 1
            elif sub == 0x0D and body:  # Extended Advertising Report (best effort)
                sub_fields = [("Num Reports", str(body[0])), ("Data", hex_bytes(body[1:], 48))]
            elif sub == 0x03 and len(body) >= 3:
                sub_fields = [
                    ("Status", "0x%02X (%s)" % (body[0], tables.status_name(body[0]))),
                    ("Connection Handle", "0x%04X" % u16(body, 1)),
                ]
            elif sub == 0x04 and len(body) >= 3:
                sub_fields = [
                    ("Status", "0x%02X (%s)" % (body[0], tables.status_name(body[0]))),
                    ("Connection Handle", "0x%04X" % u16(body, 1)),
                ]
            else:
                sub_fields = [("Data", hex_bytes(body, 32))]
            children.append(LayerNode(
                "LE Meta: %s (0x%02X)" % (sub_name, sub),
                tuple(sub_fields),
                tuple(sub_children),
            ))
        elif code in (0xFE, 0xFF):
            children.append(LayerNode("Vendor Data", (("Data", hex_bytes(params, 48)),)))
        else:
            if params:
                fields.append(("Parameters", hex_bytes(params, 32)))
        return DecodedPacket(
            packet_type=PacketType.EVENT,
            summary=summary,
            layers=(LayerNode("HCI Event", tuple(fields), tuple(children)),),
            status=status,
            handle=handle,
            event_code=code,
            event=HciEvent(code=code, name=name, params=params, status=status),
        )

    # -- ACL -----------------------------------------------------------
    def _acl(
        self,
        payload: bytes,
        l2cap_bytes: Optional[bytes],
        fragment_start: int,
        fragment_end: int,
    ) -> DecodedPacket:
        frag = parse_acl_header(payload)
        if frag is None:
            return DecodedPacket(
                packet_type=PacketType.ACL,
                summary="ACL truncated",
                layers=(LayerNode("HCI ACL", (("Error", "truncated header"),)),),
            )
        fields = [
            ("Connection Handle", "0x%04X" % frag.handle),
            ("PB Flag", "0b%s (%s)" % (format(frag.pb, "02b"), frag.pb_name)),
            ("BC Flag", "0b%s (%s)" % (format(frag.bc, "02b"), frag.bc_name)),
            ("Data Length", str(len(frag.payload))),
        ]
        children: List[LayerNode] = []
        cid = NO_CID
        att_opcode = NO_HANDLE
        l2 = l2cap_bytes if l2cap_bytes is not None else frag.payload
        if frag.is_first and len(l2) >= 4:
            cid = u16(l2, 2)
            declared = u16(l2, 0)
            l2_payload = l2[4:4 + declared]
            notes = []
            if l2cap_bytes is not None and fragment_start >= 0:
                notes.append("reassembled from #%d..#%d" % (fragment_start, fragment_end))
            l2_node = _l2cap_layer(cid, l2_payload)
            if notes:
                l2_node = LayerNode(
                    l2_node.name,
                    l2_node.fields + (("Note", "; ".join(notes)),),
                    l2_node.children,
                )
            children.append(l2_node)
            if cid == 0x0004 and l2_payload:
                att_opcode = l2_payload[0]
            status = l2_payload[3] if cid == 0x0004 and l2_payload and l2_payload[0] == 0x01 and len(l2_payload) >= 4 else NO_STATUS
            summary = "ACL handle=0x%04X cid=0x%04X len=%d" % (
                frag.handle, cid, declared,
            )
            if cid == 0x0004 and l2_payload:
                handle = _att_handle(l2_payload[0], l2_payload[1:])
                handle_text = (" handle=0x%04X" % handle) if handle >= 0 else ""
                summary = "ATT %s%s len=%d" % (
                    tables.att_name(l2_payload[0]), handle_text, declared,
                )
            elif cid in (0x0006, 0x0007) and l2_payload:
                summary = "SMP %s len=%d" % (tables.smp_name(l2_payload[0]), declared)
            elif cid in (0x0001, 0x0005) and len(l2_payload) >= 4:
                summary = "L2CAP %s len=%d" % (
                    tables.signaling_name(l2_payload[0]), declared,
                )
        else:
            status = NO_STATUS
            if frag.is_continuation:
                summary = "ACL continuation handle=0x%04X len=%d" % (
                    frag.handle, len(frag.payload),
                )
            elif frag.is_first:
                summary = "ACL first handle=0x%04X len=%d" % (
                    frag.handle, len(frag.payload),
                )
            else:
                summary = "ACL reserved-PB handle=0x%04X len=%d" % (
                    frag.handle, len(frag.payload),
                )
            if frag.payload:
                children.append(LayerNode("Fragment Data", (("Data", hex_bytes(frag.payload)),)))
        return DecodedPacket(
            packet_type=PacketType.ACL,
            summary=summary,
            layers=(LayerNode("HCI ACL Data", tuple(fields), tuple(children)),),
            status=status,
            handle=frag.handle,
            l2cap_cid=cid,
            att_opcode=att_opcode,
            fragment_start=fragment_start,
            fragment_end=fragment_end,
        )

    # -- SCO / ISO -----------------------------------------------------
    def _sco(self, payload: bytes) -> DecodedPacket:
        parsed = parse_sco_header(payload)
        if parsed is None:
            return DecodedPacket(
                packet_type=PacketType.SCO, summary="SCO truncated",
                layers=(LayerNode("HCI SCO", (("Error", "truncated header"),)),),
            )
        handle, status, length, data = parsed
        field = ("Packet Status", str(status))
        return DecodedPacket(
            packet_type=PacketType.SCO,
            summary="SCO handle=0x%04X len=%d" % (handle, len(data)),
            layers=(LayerNode("HCI SCO Data", (
                ("Connection Handle", "0x%04X" % handle), field,
                ("Data Length", str(length)),
                ("Data", hex_bytes(data, 32)),
            )),),
            handle=handle,
        )

    def _iso(self, payload: bytes) -> DecodedPacket:
        parsed = parse_iso_header(payload)
        if parsed is None:
            return DecodedPacket(
                packet_type=PacketType.ISO, summary="ISO truncated",
                layers=(LayerNode("HCI ISO", (("Error", "truncated header"),)),),
            )
        handle, pb, ts_flag, seq, sdu_len, timestamp, status, data = parsed
        fields = [
            ("Connection Handle", "0x%04X" % handle),
            ("PB Flag", {0: "first", 1: "intermediate", 2: "complete SDU",
                         3: "last"}.get(pb, str(pb))),
            ("TS Flag", str(ts_flag)),
        ]
        if seq >= 0:
            fields.append(("Packet Sequence Number", str(seq)))
        fields.append(("ISO SDU Length", str(sdu_len)))
        if status >= 0:
            fields.append(("Packet Status", {0: "valid", 1: "possibly invalid",
                                             2: "lost data", 3: "reserved"}.get(status, str(status))))
        if timestamp is not None:
            fields.append(("Timestamp", str(timestamp)))
        fields.append(("SDU", hex_bytes(data, 32)))
        return DecodedPacket(
            packet_type=PacketType.ISO,
            summary="ISO handle=0x%04X seq=%d len=%d" % (handle, seq, sdu_len),
            layers=(LayerNode("HCI ISO Data", tuple(fields)),),
            handle=handle,
        )


# ---------------------------------------------------------------------------
# ACL reassembly
# ---------------------------------------------------------------------------
@dataclass
class ReassembledPdu:
    handle: int
    direction: int
    cid: int
    declared_length: int
    payload: bytes
    start_index: int
    end_index: int
    complete: bool


class AclStreamReassembler:
    """Reassembles L2CAP PDUs from ACL fragments per (handle, direction)."""

    def __init__(self) -> None:
        self._pending: Dict[Tuple[int, int], List] = {}

    def reset(self) -> None:
        self._pending.clear()

    def feed(self, index: int, fragment: AclFragment, direction: int) -> Optional[ReassembledPdu]:
        key = (fragment.handle, direction)
        if fragment.pb == 0b11:  # reserved: never a valid start/continuation
            self._pending.pop(key, None)
            return None
        if fragment.is_first:
            self._pending[key] = [index, index, bytearray(fragment.payload)]
        else:
            pending = self._pending.get(key)
            if pending is None:
                return None
            pending[2] += fragment.payload
            pending[1] = index

        pending = self._pending.get(key)
        if pending is None:
            return None
        buffer = pending[2]
        if len(buffer) > MAX_REASSEMBLY:
            self._pending.pop(key, None)
            raise ReassemblyError("L2CAP PDU exceeds %d bytes" % MAX_REASSEMBLY)
        if len(buffer) < 4:
            return None
        declared = u16(buffer, 0)
        if declared < 0:
            return None
        total = 4 + declared
        if len(buffer) < total:
            return None
        cid = u16(buffer, 2)
        payload = bytes(buffer[4:total])
        start, end = pending[0], pending[1]
        self._pending.pop(key, None)
        return ReassembledPdu(
            handle=fragment.handle,
            direction=direction,
            cid=cid,
            declared_length=declared,
            payload=payload,
            start_index=start,
            end_index=end,
            complete=True,
        )
