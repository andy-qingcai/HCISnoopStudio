"""Value objects for the HCI capture domain."""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass
from typing import Iterable, Optional, Tuple

from .enums import DatalinkType, Direction, RecordKind, TimeBase

NO_STATUS = -1
NO_HANDLE = -1
NO_CID = -1
MAX_HANDLE = 0x0FFF


@dataclass(frozen=True)
class BtAddress:
    """Six-byte Bluetooth device address, displayed as AA:BB:CC:DD:EE:FF."""

    raw: bytes

    def __post_init__(self) -> None:
        if len(self.raw) != 6:
            raise ValueError("Bluetooth address must be exactly 6 bytes")

    @classmethod
    def parse(cls, text: str) -> "BtAddress":
        cleaned = text.strip().replace(":", "").replace("-", "").replace(".", "")
        if len(cleaned) != 12:
            raise ValueError("Bluetooth address must have 12 hex digits: %r" % text)
        return cls(bytes.fromhex(cleaned))

    @classmethod
    def from_int(cls, value: int, little_endian: bool = True) -> "BtAddress":
        raw = value.to_bytes(6, "little" if little_endian else "big")
        return cls(raw)

    @classmethod
    def from_hci(cls, raw: bytes) -> "BtAddress":
        """HCI carries BD_ADDR least-significant byte first; store canonical MSB-first."""
        if len(raw) != 6:
            raise ValueError("Bluetooth address must be exactly 6 bytes")
        return cls(bytes(reversed(raw)))

    def __str__(self) -> str:
        return ":".join("%02X" % b for b in self.raw)

    def hex(self) -> str:
        return self.raw.hex().upper()

    def matches_prefix(self, text: str) -> bool:
        """Case-insensitive prefix match ignoring separators.

        ``addr:aa:bb`` matches ``AA:BB:CC:DD:EE:FF``.  An empty prefix
        matches everything (callers should avoid it).
        """
        needle = text.strip().replace(":", "").replace("-", "").upper()
        return self.hex().startswith(needle)


@dataclass(frozen=True)
class Handle:
    """12-bit HCI connection handle.

    Handles are reused by controllers; never identify a connection by this
    value alone over a whole capture (see ConnectionEpoch).
    """

    value: int

    def __post_init__(self) -> None:
        if not 0 <= self.value <= MAX_HANDLE:
            raise ValueError("HCI handle out of range: %r" % self.value)

    def __str__(self) -> str:
        return "0x%04X" % self.value


@dataclass(frozen=True)
class Status:
    """HCI status code; ``present=False`` means the packet has no status field."""

    value: int = NO_STATUS
    present: bool = False

    @classmethod
    def from_int(cls, value: int) -> "Status":
        if value is None or value < 0:
            return cls(NO_STATUS, False)
        return cls(value, True)

    @property
    def is_success(self) -> bool:
        return self.present and self.value == 0

    @property
    def is_error(self) -> bool:
        return self.present and self.value != 0

    def __str__(self) -> str:
        return ("0x%02X" % self.value) if self.present else "-"


@dataclass(frozen=True)
class TimeRange:
    """Half-open interval [start_ns, end_ns).

    Each bound can be relative to the first record (default) or absolute UTC
    nanoseconds.  Mixing the two is allowed (e.g. relative start, absolute
    end), which is why the flags live on the bounds rather than the query.
    """

    start_ns: Optional[int] = None
    end_ns: Optional[int] = None
    start_relative: bool = True
    end_relative: bool = True

    def contains(self, ns: int, base_ns: int = 0) -> bool:
        if self.start_ns is not None:
            start = self.start_ns + (base_ns if self.start_relative else 0)
            if ns < start:
                return False
        if self.end_ns is not None:
            end = self.end_ns + (base_ns if self.end_relative else 0)
            if ns >= end:
                return False
        return True

    @property
    def is_empty(self) -> bool:
        if self.start_ns is None or self.end_ns is None:
            return False
        if self.start_relative != self.end_relative:
            return False
        return self.start_ns >= self.end_ns

    def __str__(self) -> str:
        def _fmt(v: Optional[int], relative: bool) -> str:
            if v is None:
                return "*"
            if relative:
                return "+%.3fs" % (v / 1_000_000_000.0)
            return "@%.3f" % (v / 1_000_000_000.0)

        return "[%s, %s)" % (
            _fmt(self.start_ns, self.start_relative),
            _fmt(self.end_ns, self.end_relative),
        )


@dataclass(frozen=True)
class L2capCid:
    """L2CAP channel identifier with fixed-channel names."""

    value: int

    FIXED_NAMES = {
        0x0001: "BR/EDR signaling",
        0x0002: "Connectionless",
        0x0003: "AMP",
        0x0004: "ATT",
        0x0005: "LE signaling",
        0x0006: "SMP",
        0x0007: "BR/EDR SMP",
    }

    @property
    def is_fixed(self) -> bool:
        return self.value in self.FIXED_NAMES

    @property
    def name(self) -> str:
        return self.FIXED_NAMES.get(self.value, "dynamic")

    def __str__(self) -> str:
        if self.is_fixed:
            return "0x%04X (%s)" % (self.value, self.name)
        return "0x%04X" % self.value


@dataclass(frozen=True)
class Timestamp:
    """A record timestamp normalized to UTC nanoseconds.

    ``raw_us`` is the value from the btsnoop record header; ``time_base``
    records how it was interpreted (Android writes Unix epoch microseconds,
    while the Symbian spec says microseconds since year 0).
    """

    raw_us: int
    utc_ns: int
    time_base: TimeBase = TimeBase.UNKNOWN
    inferred: bool = False

    def iso_utc(self) -> str:
        """ISO-8601 UTC with millisecond precision, e.g. 2026-12-14T10:00:00.123Z."""
        sec, ns = divmod(self.utc_ns, 1_000_000_000)
        dt = _dt.datetime.fromtimestamp(sec, tz=_dt.timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S") + (".%03dZ" % (ns // 1_000_000))

    def iso_local(self) -> str:
        sec, ns = divmod(self.utc_ns, 1_000_000_000)
        dt = _dt.datetime.fromtimestamp(sec).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M:%S") + (".%03d" % (ns // 1_000_000))

    def relative_ms(self, base_ns: int) -> float:
        return (self.utc_ns - base_ns) / 1_000_000.0


@dataclass(frozen=True)
class RecordFlags:
    """Decoded btsnoop flags plus the cumulative drop counter."""

    raw: int
    direction: Direction
    kind: RecordKind
    drops: int = 0

    @classmethod
    def from_raw(cls, raw: int, drops: int = 0) -> "RecordFlags":
        return cls(
            raw=raw,
            direction=Direction.from_raw(raw),
            kind=RecordKind.from_raw(raw),
            drops=drops,
        )

    @property
    def is_command_or_event(self) -> bool:
        return self.kind is RecordKind.COMMAND_OR_EVENT


@dataclass(frozen=True)
class CaptureId:
    """Identity of a capture file (used for display and cache keys)."""

    path: str
    size: int
    mtime_ns: int
    header_fingerprint: str = ""

    def __str__(self) -> str:
        return self.path


@dataclass(frozen=True)
class CaptureHeader:
    """btsnoop file header."""

    version: int
    datalink: int
    magic_ok: bool = True

    @property
    def datalink_type(self) -> Optional[DatalinkType]:
        try:
            return DatalinkType(self.datalink)
        except ValueError:
            return None

    @property
    def datalink_label(self) -> str:
        known = self.datalink_type
        return known.label if known is not None else "Unknown (%d)" % self.datalink


def iter_flag_pairs(flags: Iterable[RecordFlags]) -> Iterable[Tuple[int, int]]:
    """Small helper kept for tests/utilities: (raw, drops) pairs."""
    for f in flags:
        yield f.raw, f.drops
