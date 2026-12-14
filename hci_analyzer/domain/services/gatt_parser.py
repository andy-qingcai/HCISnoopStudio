"""ATT/GATT PDU inspection used by indexing, detail and payload filters.

``inspect_att`` accepts a complete ATT PDU (after the L2CAP header) and
extracts the primary attribute handle, all handles seen, the value bytes and
any 16/128-bit UUIDs that can be identified without cross-packet state.
Heuristics for discovery responses are documented next to each branch.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from ..model.gatt import GattUuid


def _u8(data: bytes, offset: int) -> int:
    return data[offset] if 0 <= offset < len(data) else -1


def _u16(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        return -1
    return data[offset] | (data[offset + 1] << 8)


@dataclass(frozen=True)
class AttPduInfo:
    opcode: int
    att_handle: int = -1          # primary/single handle
    handles: Tuple[int, ...] = ()  # all handles touched
    value: bytes = b""            # ATT value payload (best effort)
    uuids: Tuple[GattUuid, ...] = ()
    # (value_handle, UUID) from Characteristic Declarations
    declarations: Tuple[Tuple[int, GattUuid], ...] = ()
    # (start_handle, end_handle, UUID) from Read By Group Type responses
    services: Tuple[Tuple[int, int, GattUuid], ...] = ()

    @property
    def first_uuid_short(self) -> int:
        for uuid in self.uuids:
            if uuid.is_16:
                return uuid.short
        return -1

    @property
    def uuid_text(self) -> str:
        return "; ".join(uuid.label for uuid in self.uuids)


def _uuid_from_attr_value(value: bytes) -> Optional[GattUuid]:
    """Heuristics for attribute values that contain a UUID.

    * Read By Type Response for type 0x2800/0x2801: value is the UUID alone.
    * Characteristic declaration (0x2803): properties:u8, value_handle:u16,
      UUID:u16|u128 -> lengths 5 or 19.
    * Include declaration (0x2802): handle:u16, end:u16, UUID:u16|u128 ->
      lengths 6 or 20.
    """
    n = len(value)
    if n in (5, 19) and (value[0] & 0xC0) == 0:
        try:
            return GattUuid.from_le_bytes(value[3:])
        except ValueError:
            return None
    if n in (6, 20):
        try:
            return GattUuid.from_le_bytes(value[4:])
        except ValueError:
            return None
    if n in (2, 16):
        try:
            return GattUuid.from_le_bytes(value)
        except ValueError:
            return None
    return None


def inspect_att(pdu: bytes) -> Optional[AttPduInfo]:
    if not pdu:
        return None
    opcode = pdu[0]
    a = pdu[1:]
    handles: List[int] = []
    uuids: List[GattUuid] = []
    att_handle = -1
    value = b""

    def add_handle(handle: int) -> None:
        nonlocal att_handle
        if handle >= 0:
            handles.append(handle)
            if att_handle < 0:
                att_handle = handle

    declarations = []
    services = []

    def add_uuid(uuid: Optional[GattUuid]) -> None:
        if uuid is not None and uuid not in uuids:
            uuids.append(uuid)

    if opcode == 0x01 and len(a) >= 4:  # Error Response: req, handle, error
        add_handle(_u16(a, 1))
        value = bytes([a[3]])
    elif opcode in (0x02, 0x03):  # MTU exchange
        value = a[:2]
    elif opcode == 0x04 and len(a) >= 4:  # Find Information Request
        pass
    elif opcode == 0x05 and a:  # Find Information Response
        fmt = a[0]
        pos = 1
        step = 4 if fmt == 1 else 18 if fmt == 2 else 0
        while step and pos + step <= len(a):
            add_handle(_u16(a, pos))
            try:
                add_uuid(GattUuid.from_le_bytes(a[pos + 2:pos + step]))
            except ValueError:
                pass
            pos += step
        value = a[1:]
    elif opcode == 0x06 and len(a) >= 6:  # Find By Type Value Request
        add_uuid(_uuid_from_bytes(a[4:6]))
        value = a[6:]
    elif opcode == 0x07:  # Find By Type Value Response
        pos = 0
        while pos + 4 <= len(a):
            add_handle(_u16(a, pos))
            add_handle(_u16(a, pos + 2))
            pos += 4
        value = a
    elif opcode == 0x08 and len(a) >= 6:  # Read By Type Request
        add_uuid(_uuid_from_type_bytes(a[4:]))
    elif opcode == 0x09 and a:  # Read By Type Response
        length = a[0]
        pos = 1
        while length >= 2 and pos + length <= len(a):
            handle = _u16(a, pos)
            add_handle(handle)
            entry_value = a[pos + 2:pos + length]
            add_uuid(_uuid_from_attr_value(entry_value))
            declaration = _declaration_from_value(entry_value)
            if declaration is not None:
                declarations.append(declaration)
            value += entry_value
            pos += length
    elif opcode == 0x0A and len(a) >= 2:  # Read Request
        add_handle(_u16(a, 0))
    elif opcode == 0x0B:  # Read Response
        value = a
    elif opcode == 0x0C and len(a) >= 2:  # Read Blob Request
        add_handle(_u16(a, 0))
        value = a[2:4]
    elif opcode == 0x0D:  # Read Blob Response
        value = a
    elif opcode == 0x0E:  # Read Multiple Request
        for pos in range(0, len(a) - 1, 2):
            add_handle(_u16(a, pos))
    elif opcode == 0x0F:  # Read Multiple Response
        value = a
    elif opcode == 0x10 and len(a) >= 6:  # Read By Group Type Request
        add_uuid(_uuid_from_type_bytes(a[4:]))
    elif opcode == 0x11 and a:  # Read By Group Type Response
        length = a[0]
        pos = 1
        while length >= 4 and pos + length <= len(a):
            add_handle(_u16(a, pos))
            add_handle(_u16(a, pos + 2))
            group_value = a[pos + 4:pos + length]
            try:
                service_uuid = GattUuid.from_le_bytes(group_value)
            except ValueError:
                service_uuid = None
            add_uuid(service_uuid)
            if service_uuid is not None:
                services.append((_u16(a, pos), _u16(a, pos + 2), service_uuid))
            value += group_value
            pos += length
    elif opcode in (0x12, 0x52, 0xD2) and len(a) >= 2:  # Write / Write Cmd / Signed
        add_handle(_u16(a, 0))
        value = a[2:] if opcode != 0xD2 else a[2:-12]
    elif opcode == 0x13:  # Write Response
        pass
    elif opcode in (0x16, 0x17) and len(a) >= 4:  # Prepare Write
        add_handle(_u16(a, 0))
        value = a[4:]
    elif opcode == 0x18:  # Execute Write Request
        value = a[:1]
    elif opcode == 0x19:  # Execute Write Response
        pass
    elif opcode in (0x1B, 0x1D) and len(a) >= 2:  # Notification / Indication
        add_handle(_u16(a, 0))
        value = a[2:]
    elif opcode == 0x1E:  # Confirmation
        pass
    elif opcode == 0x20:  # Read Multiple Variable Length Request
        for pos in range(0, len(a) - 1, 2):
            add_handle(_u16(a, pos))
    elif opcode == 0x21:  # Read Multiple Variable Length Response
        value = a
    elif opcode == 0x23:  # Multiple Handle Value Notification
        pos = 0
        while pos + 3 <= len(a):
            add_handle(_u16(a, pos))
            length = a[pos + 2]
            value += a[pos + 3:pos + 3 + length]
            pos += 3 + length
    else:
        value = a

    return AttPduInfo(
        opcode=opcode,
        att_handle=att_handle,
        handles=tuple(handles),
        value=value,
        uuids=tuple(uuids),
        declarations=tuple(declarations),
        services=tuple(services),
    )


def _declaration_from_value(value: bytes):
    """Characteristic Declaration -> (value_handle, UUID), or None."""
    if len(value) in (5, 19) and (value[0] & 0xC0) == 0:
        try:
            return _u16(value, 1), GattUuid.from_le_bytes(value[3:])
        except ValueError:
            return None
    return None


def _uuid_from_bytes(raw: bytes) -> Optional[GattUuid]:
    try:
        return GattUuid.from_le_bytes(raw)
    except ValueError:
        return None


def _uuid_from_type_bytes(raw: bytes) -> Optional[GattUuid]:
    if len(raw) >= 16:
        return _uuid_from_bytes(raw[:16])
    if len(raw) >= 2:
        return _uuid_from_bytes(raw[:2])
    return None


def att_value_search_text(value: bytes) -> str:
    """Text blob a value regex is applied to: hex (lower/upper/spaced) + ASCII."""
    lower = value.hex()
    upper = lower.upper()
    spaced = " ".join("%02X" % b for b in value)
    ascii_text = "".join(chr(b) if 32 <= b < 127 else "." for b in value)
    return "%s|%s|%s|%s" % (lower, upper, spaced, ascii_text)
