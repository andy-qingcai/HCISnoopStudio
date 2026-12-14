"""Ports (interfaces) owned by the domain/application layers.

Infrastructure implements these; domain services only see the protocols.
``RecordIndexView`` exposes read-only sequences instead of a ``facts_at`` call
per record because query scanning must not allocate a value object for every
record (1M * object is both slow and memory hungry).  The columnar adapter
uses ``array`` which already satisfies ``Sequence[int]``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional, Protocol, Sequence

from .model.record import RecordFacts, RecordHeader

if TYPE_CHECKING:  # pragma: no cover
    from .model.capture import Capture

# stage name, processed, total (-1 when unknown)
ProgressCallback = Callable[[str, int, int], None]
CancelCheck = Callable[[], bool]


class RecordIndexView(Protocol):
    """Read-only, column-oriented view of all records in a capture."""

    record_count: int

    # One entry per record; concrete types are array('B'/'H'/'h'/'I'/'Q').
    categories: Sequence[int]
    subtypes: Sequence[int]
    statuses: Sequence[int]
    handles: Sequence[int]
    att_handles: Sequence[int]
    uuid16s: Sequence[int]
    service_uuid16s: Sequence[int]
    cids: Sequence[int]
    lengths: Sequence[int]
    orig_lengths: Sequence[int]
    timestamps_ns: Sequence[int]
    epoch_ids: Sequence[int]
    packet_types: Sequence[int]
    flags: Sequence[int]

    # Text pool: UTF-8 summaries concatenated, offsets has record_count+1 entries.
    summary_pool: bytes
    summary_offsets: Sequence[int]

    def summary_at(self, index: int) -> str:
        ...

    def header_at(self, index: int) -> RecordHeader:
        ...

    def facts_at(self, index: int) -> RecordFacts:
        ...


class CaptureRepository(Protocol):
    """Opens a capture file and serves record bytes on demand."""

    def open(
        self,
        path: str,
        progress: Optional[ProgressCallback] = None,
        cancelled: Optional[CancelCheck] = None,
    ) -> "Capture":
        ...

    def read_record_bytes(self, capture: "Capture", index: int) -> bytes:
        """Return the full record payload including the HCI packet type byte."""
        ...

    def read_payload(self, capture: "Capture", index: int) -> bytes:
        """Return HCI packet bytes without the H4 packet type indicator."""
        ...

    def source_label(self, capture: "Capture", index: int) -> str:
        """Human-readable source file for merged/folder captures."""
        ...

    def close(self) -> None:
        ...
