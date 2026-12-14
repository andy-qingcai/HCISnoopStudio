"""Decoded packet representation for the detail view.

The decoder produces a tree of ``LayerNode`` objects; each node carries only
display-ready string fields so the presentation layer never touches bytes.
Raw bytes for the hex view are supplied separately by the application layer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

from .enums import PacketType

Field = Tuple[str, str]


@dataclass(frozen=True)
class LayerNode:
    """One protocol layer or field group in the detail tree."""

    name: str
    fields: Tuple[Field, ...] = ()
    children: Tuple["LayerNode", ...] = ()

    def add(self, child: "LayerNode") -> "LayerNode":
        return LayerNode(self.name, self.fields, self.children + (child,))

    def walk(self):
        yield self
        for child in self.children:
            for node in child.walk():
                yield node

    def to_text(self, indent: int = 0) -> str:
        lines = ["%s%s" % ("  " * indent, self.name)]
        for key, value in self.fields:
            lines.append("%s  %s: %s" % ("  " * indent, key, value))
        for child in self.children:
            lines.append(child.to_text(indent + 1))
        return "\n".join(lines)


@dataclass(frozen=True)
class HciCommand:
    opcode: int
    ogf: int
    ocf: int
    name: str
    params: bytes = b""
    status: int = -1

    @property
    def opcode_hex(self) -> str:
        return "0x%04X" % self.opcode


@dataclass(frozen=True)
class HciEvent:
    code: int
    name: str
    params: bytes = b""
    subevent: int = -1
    subevent_name: str = ""
    related_opcode: int = -1
    status: int = -1


@dataclass(frozen=True)
class DecodedPacket:
    """Result of deep-decoding one HCI packet."""

    packet_type: int
    summary: str
    layers: Tuple[LayerNode, ...] = ()
    status: int = -1
    handle: int = -1
    l2cap_cid: int = -1
    att_opcode: int = -1
    opcode: int = -1
    event_code: int = -1
    command: Optional[HciCommand] = None
    event: Optional[HciEvent] = None
    fragment_start: int = -1
    fragment_end: int = -1
    notes: Tuple[str, ...] = ()

    @property
    def fragment_range(self) -> Optional[Tuple[int, int]]:
        if self.fragment_start < 0:
            return None
        return self.fragment_start, self.fragment_end

    @property
    def fragment_count(self) -> int:
        if self.fragment_start < 0:
            return 0
        return self.fragment_end - self.fragment_start + 1

    def text(self) -> str:
        return "\n".join(node.to_text() for node in self.layers)


@dataclass(frozen=True)
class AclFragment:
    """Parsed ACL header; payload excludes the 4-byte ACL header."""

    handle: int
    pb: int
    bc: int
    payload: bytes = field(default=b"")

    @property
    def pb_name(self) -> str:
        # Core 5.4: 0/2 start an L2CAP PDU (non-flushable / flushable),
        # 1 continues it, 3 is reserved.
        return {
            0b00: "first (non-flushable)",
            0b01: "continuation",
            0b10: "first (flushable)",
            0b11: "reserved",
        }.get(self.pb, "reserved")

    @property
    def bc_name(self) -> str:
        return {
            0b00: "point-to-point",
            0b01: "broadcast active",
            0b10: "broadcast piconet",
        }.get(self.bc, "reserved")

    @property
    def is_first(self) -> bool:
        return self.pb in (0b00, 0b10)

    @property
    def is_continuation(self) -> bool:
        return self.pb == 0b01
