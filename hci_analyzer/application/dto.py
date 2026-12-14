"""Application DTOs: plain data handed to the presentation layer."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from ..domain.model.connection import ConnectionEpoch
from ..domain.model.enums import PacketCategory, PacketType
from ..domain.model.packet import DecodedPacket
from ..domain.model.statistics import CaptureStatistics
from ..domain.model.values import CaptureHeader

NO = "-"


@dataclass(frozen=True)
class CaptureInfo:
    path: str
    size: int
    record_count: int
    header: CaptureHeader
    stats: CaptureStatistics
    connections: Tuple[ConnectionEpoch, ...]
    notes: Tuple[str, ...]
    elapsed_ms: float = 0.0

    @property
    def title(self) -> str:
        name = self.path.rsplit("/", 1)[-1]
        return "%s  (%d records)" % (name, self.record_count)


@dataclass(frozen=True)
class RecordRow:
    index: int
    source_file: str
    time_ns: int
    time_text: str
    rel_text: str
    direction: str
    packet_type: str
    category: PacketCategory
    subtype: str
    summary: str
    handle: str
    att_handle: str
    status: str
    length: int
    truncated: bool = False

    def as_values(self) -> Tuple[str, ...]:
        return (
            str(self.index),
            self.source_file,
            self.time_text,
            self.rel_text,
            self.direction,
            self.packet_type,
            self.category.label,
            self.summary,
            self.handle,
            self.att_handle,
            self.status,
            str(self.length),
        )


@dataclass(frozen=True)
class PageResult:
    rows: List[RecordRow]
    total: int
    page: int
    page_size: int
    elapsed_ms: float = 0.0
    cancelled: bool = False

    @property
    def page_count(self) -> int:
        if self.total <= 0:
            return 1
        return (self.total + self.page_size - 1) // self.page_size

    @property
    def has_previous(self) -> bool:
        return self.page > 0

    @property
    def has_next(self) -> bool:
        return self.page + 1 < self.page_count


@dataclass(frozen=True)
class RecordDetail:
    index: int
    time_text: str
    direction: str
    packet_type: int
    summary: str
    decoded: DecodedPacket
    hex_dump: str
    raw_length: int
    notes: Tuple[str, ...] = ()

    @property
    def fragment_text(self) -> str:
        if self.decoded.fragment_start < 0 or self.decoded.fragment_count <= 1:
            return ""
        return "#%d..#%d (%d fragments)" % (
            self.decoded.fragment_start,
            self.decoded.fragment_end,
            self.decoded.fragment_count,
        )


@dataclass(frozen=True)
class ConnectionRow:
    epoch_id: int
    handle: str
    address: str
    role: str
    start_index: int
    end_index: str
    evidence: str

    def as_values(self) -> Tuple[str, ...]:
        return (
            str(self.epoch_id),
            self.handle,
            self.address,
            self.role,
            str(self.start_index),
            self.end_index,
            self.evidence,
        )


@dataclass(frozen=True)
class ExportReport:
    path: str
    rows: int
    bytes_written: int
    cancelled: bool
    elapsed_ms: float = 0.0


@dataclass(frozen=True)
class OpenResult:
    session: "object"  # CaptureSession, typed loosely to avoid a cycle
    info: CaptureInfo


def packet_type_label(code: int) -> str:
    try:
        return PacketType(code).label
    except ValueError:
        return "0x%02X" % code


def handle_label(value: int) -> str:
    return "0x%04X" % value if value is not None and value >= 0 else NO


def status_label(value: int) -> str:
    return str(value) if value is not None and value >= 0 else NO
