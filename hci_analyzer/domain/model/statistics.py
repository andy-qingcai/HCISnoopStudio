"""Capture statistics value object."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Tuple

from .enums import PacketCategory


@dataclass(frozen=True)
class CaptureStatistics:
    """Immutable snapshot computed during indexing."""

    record_count: int = 0
    bytes_included: int = 0
    bytes_original: int = 0
    first_ns: int = 0
    last_ns: int = 0
    skipped_records: int = 0
    out_of_order_timestamps: int = 0
    length_anomalies: int = 0
    truncated_records: int = 0
    total_drops: int = 0
    category_counts: Tuple[Tuple[PacketCategory, int], ...] = ()
    error_count: int = 0
    status_count: int = 0
    connection_count: int = 0
    top_commands: Tuple[Tuple[str, int], ...] = ()
    top_events: Tuple[Tuple[str, int], ...] = ()
    top_att: Tuple[Tuple[str, int], ...] = ()
    top_errors: Tuple[Tuple[str, int], ...] = ()

    @property
    def duration_ns(self) -> int:
        return max(0, self.last_ns - self.first_ns)

    def count(self, category: PacketCategory) -> int:
        for cat, n in self.category_counts:
            if cat is category:
                return n
        return 0

    def as_dict(self) -> Dict[str, object]:
        return {
            "record_count": self.record_count,
            "bytes_included": self.bytes_included,
            "first_ns": self.first_ns,
            "last_ns": self.last_ns,
            "duration_s": self.duration_ns / 1_000_000_000.0,
            "skipped_records": self.skipped_records,
            "out_of_order_timestamps": self.out_of_order_timestamps,
            "length_anomalies": self.length_anomalies,
            "truncated_records": self.truncated_records,
            "total_drops": self.total_drops,
            "error_count": self.error_count,
            "connection_count": self.connection_count,
            "categories": {
                cat.name: n for cat, n in self.category_counts
            },
            "top_commands": dict(self.top_commands),
            "top_events": dict(self.top_events),
            "top_att": dict(self.top_att),
            "top_errors": dict(self.top_errors),
        }
