"""Record-level domain model."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from .enums import PacketCategory, PacketType
from .values import NO_CID, NO_HANDLE, NO_STATUS, RecordFlags, Timestamp


@dataclass(frozen=True)
class RecordHeader:
    """The btsnoop record metadata, independent of where it is stored."""

    original_length: int
    included_length: int
    flags: RecordFlags
    timestamp: Timestamp

    @property
    def is_truncated(self) -> bool:
        return self.included_length < self.original_length

    @property
    def length_anomaly(self) -> bool:
        return self.included_length > self.original_length


@dataclass(frozen=True)
class RecordFacts:
    """Compact, index-time facts used for display, filtering and statistics.

    This is a *derived* value object: it can always be recomputed from the
    record bytes.  The columnar index stores the same information in arrays;
    ``RecordFacts`` is the convenient view handed to application code.
    """

    category: PacketCategory
    subtype: int = -1
    subtype_name: str = ""
    status: int = NO_STATUS
    handle: int = NO_HANDLE
    att_handle: int = NO_HANDLE
    uuid16: int = -1
    service_uuid16: int = -1
    cid: int = NO_CID
    summary: str = ""

    @property
    def has_status(self) -> bool:
        return self.status >= 0

    @property
    def is_error(self) -> bool:
        return self.status > 0


@dataclass(frozen=True)
class SnoopRecord:
    """A single record materialized for detail/export.

    ``payload`` (HCI bytes after the packet-type indicator) is intentionally
    not part of the aggregate: the repository reads it on demand.
    """

    index: int
    header: RecordHeader
    packet_type: PacketType
    facts: RecordFacts

    @property
    def direction_label(self) -> str:
        return self.header.flags.direction.short

    @property
    def length(self) -> int:
        return self.header.included_length
