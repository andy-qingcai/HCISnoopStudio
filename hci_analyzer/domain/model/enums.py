"""Enumerations shared by the domain model.

Values are stable on purpose: they are written into the columnar index as
small integers, so reordering an enum would silently corrupt a *live* index.
Add new members at the end (or with explicit values) and keep the mapping
tables in ``domain.services.tables`` in sync.
"""
from __future__ import annotations

from enum import IntEnum


class Direction(IntEnum):
    """btsnoop flags bit 0: 0 = sent (host->controller), 1 = received."""

    HOST_TO_CONTROLLER = 0
    CONTROLLER_TO_HOST = 1

    @property
    def short(self) -> str:
        return "TX" if self is Direction.HOST_TO_CONTROLLER else "RX"

    @property
    def arrow(self) -> str:
        return "H\u2192C" if self is Direction.HOST_TO_CONTROLLER else "C\u2192H"

    @classmethod
    def from_raw(cls, raw: int) -> "Direction":
        return cls(raw & 0x01)


class RecordKind(IntEnum):
    """btsnoop flags bit 1: 0 = data, 1 = command or event."""

    DATA = 0
    COMMAND_OR_EVENT = 1

    @classmethod
    def from_raw(cls, raw: int) -> "RecordKind":
        return cls((raw >> 1) & 0x01)


class DatalinkType(IntEnum):
    """btsnoop datalink types.

    Values match Wireshark's wiretap/btsnoop.c (which in turn matches the
    Symbian logger constants).  Android writes 1002 (H4 with pseudo-header):
    every record starts with a one-byte HCI packet type indicator.
    1001 (H1) has no indicator; the packet type must be inferred from the
    btsnoop direction/command-event flags.
    """

    HCI_H1 = 1001
    HCI_H4 = 1002
    BCSP = 1003
    H5 = 1004
    LINUX_MONITOR = 2001
    BLUEZ5_SIMULATOR = 2002

    @property
    def label(self) -> str:
        return {
            DatalinkType.HCI_H1: "HCI H1",
            DatalinkType.HCI_H4: "HCI H4 (with packet type)",
            DatalinkType.BCSP: "HCI BCSP (unsupported)",
            DatalinkType.H5: "HCI H5 (unsupported)",
            DatalinkType.LINUX_MONITOR: "Linux Monitor (unsupported)",
            DatalinkType.BLUEZ5_SIMULATOR: "BlueZ 5 Simulator (unsupported)",
        }.get(self, "Unknown")

    @property
    def has_packet_type_byte(self) -> bool:
        return self is DatalinkType.HCI_H4


class PacketType(IntEnum):
    """HCI packet type indicator byte (first byte of every btsnoop record)."""

    COMMAND = 0x01
    ACL = 0x02
    SCO = 0x03
    EVENT = 0x04
    ISO = 0x05

    @property
    def label(self) -> str:
        return {
            PacketType.COMMAND: "Command",
            PacketType.ACL: "ACL",
            PacketType.SCO: "SCO",
            PacketType.EVENT: "Event",
            PacketType.ISO: "ISO",
        }.get(self, "Unknown")


class PacketCategory(IntEnum):
    """Display/statistics category for one record.

    ACL continuation fragments are intentionally *not* attributed to the
    reassembled PDU category (they would be double counted); they stay in
    ACL_OTHER.  The summary marks them as ``continuation``.
    """

    COMMAND = 1
    EVENT = 2
    ACL_ATT = 3
    ACL_SMP = 4
    ACL_L2CAP_SIGNALING = 5
    ACL_RFCOMM = 6
    ACL_SDP = 7
    ACL_OTHER = 8
    SCO = 9
    ISO = 10
    VENDOR = 11
    UNKNOWN = 12

    @property
    def label(self) -> str:
        return {
            PacketCategory.COMMAND: "HCI Command",
            PacketCategory.EVENT: "HCI Event",
            PacketCategory.ACL_ATT: "ACL \u00b7 ATT",
            PacketCategory.ACL_SMP: "ACL \u00b7 SMP",
            PacketCategory.ACL_L2CAP_SIGNALING: "ACL \u00b7 L2CAP Signaling",
            PacketCategory.ACL_RFCOMM: "ACL \u00b7 RFCOMM",
            PacketCategory.ACL_SDP: "ACL \u00b7 SDP",
            PacketCategory.ACL_OTHER: "ACL \u00b7 Other",
            PacketCategory.SCO: "SCO",
            PacketCategory.ISO: "ISO",
            PacketCategory.VENDOR: "Vendor",
            PacketCategory.UNKNOWN: "Unknown",
        }.get(self, "Unknown")

    @property
    def is_acl(self) -> bool:
        return bool(
            PacketCategory.ACL_ATT <= self <= PacketCategory.ACL_OTHER
        )


class TimeBase(IntEnum):
    """How the raw btsnoop microsecond timestamp should be interpreted."""

    UNIX_EPOCH = 1
    YEAR_ZERO = 2
    UNKNOWN = 3

    @property
    def label(self) -> str:
        return {
            TimeBase.UNIX_EPOCH: "Unix epoch",
            TimeBase.YEAR_ZERO: "Year 0 (btsnoop spec)",
            TimeBase.UNKNOWN: "Unknown",
        }.get(self, "Unknown")


class QueryStatusOp(IntEnum):
    EQ = 1
    NE = 2
    NONZERO = 3


class SortKey(IntEnum):
    INDEX = 1
    TIME = 2
    LENGTH = 3
    STATUS = 4


CATEGORY_CHOICES = tuple(PacketCategory)
