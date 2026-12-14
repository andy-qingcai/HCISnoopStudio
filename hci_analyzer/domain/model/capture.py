"""The Capture aggregate root.

The aggregate holds the immutable header, the memory-efficient record index
(a domain port), derived connection epochs and statistics.  It deliberately
does not hold payload bytes: those are read on demand by the repository.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional, Tuple

from .connection import ConnectionEpoch
from .statistics import CaptureStatistics
from .values import CaptureHeader, CaptureId

if TYPE_CHECKING:  # pragma: no cover - import cycle guard
    from ..ports import RecordIndexView


@dataclass
class Capture:
    id: CaptureId
    header: CaptureHeader
    index: "RecordIndexView"
    statistics: CaptureStatistics = field(default_factory=CaptureStatistics)
    connections: Tuple[ConnectionEpoch, ...] = ()
    notes: Tuple[str, ...] = ()

    @property
    def record_count(self) -> int:
        return self.index.record_count

    def connection_for(self, handle: int, index: int) -> Optional[ConnectionEpoch]:
        """Return the epoch active at ``index`` for ``handle``, if any."""
        for epoch in self.connections:
            if epoch.handle.value == handle and epoch.contains_record(index):
                return epoch
        return None

    def epoch_by_id(self, epoch_id: int) -> Optional[ConnectionEpoch]:
        if 0 <= epoch_id < len(self.connections):
            epoch = self.connections[epoch_id]
            if epoch.epoch_id == epoch_id:
                return epoch
        for epoch in self.connections:
            if epoch.epoch_id == epoch_id:
                return epoch
        return None
