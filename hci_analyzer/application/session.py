"""Runtime handle for an opened, indexed capture.

The session is owned by the UI's worker/controller.  It is not thread-safe by
itself; the application deliberately serializes all operations through one
worker thread (see docs/05-detailed-design/gui.md).
"""
from __future__ import annotations

from typing import List, Optional

from ..domain.model.capture import Capture
from ..domain.model.query import LogQuery, QueryResult
from ..domain.ports import CaptureRepository
from ..domain.services.decoder import ProtocolDecoder
from ..domain.services.query_matcher import QueryMatcher
from .dto import CaptureInfo, ConnectionRow
from .timefmt import format_duration_ms


class CaptureSession:
    def __init__(
        self,
        capture: Capture,
        repository: CaptureRepository,
        decoder: Optional[ProtocolDecoder] = None,
        matcher: Optional[QueryMatcher] = None,
        elapsed_ms: float = 0.0,
    ) -> None:
        self.capture = capture
        self.repository = repository
        self.decoder = decoder or ProtocolDecoder()
        self.matcher = matcher or QueryMatcher(capture.connections)
        self.elapsed_ms = elapsed_ms
        self.query = LogQuery()
        self.result = QueryResult(indices=(), total=0)

    @property
    def base_ns(self) -> int:
        if self.capture.record_count == 0:
            return 0
        return self.capture.index.timestamps_ns[0]

    def info(self) -> CaptureInfo:
        return CaptureInfo(
            path=self.capture.id.path,
            size=self.capture.id.size,
            record_count=self.capture.record_count,
            header=self.capture.header,
            stats=self.capture.statistics,
            connections=self.capture.connections,
            notes=self.capture.notes,
            elapsed_ms=self.elapsed_ms,
        )

    def connection_rows(self) -> List[ConnectionRow]:
        rows = []
        for epoch in self.capture.connections:
            rows.append(ConnectionRow(
                epoch_id=epoch.epoch_id,
                handle=str(epoch.handle),
                address=epoch.address_label,
                role=epoch.role,
                start_index=epoch.start_index,
                end_index=str(epoch.end_index) if epoch.end_index >= 0 else "open",
                evidence=epoch.evidence,
            ))
        return rows

    def summary_line(self) -> str:
        stats = self.capture.statistics
        duration = format_duration_ms(stats.duration_ns / 1_000_000.0)
        return "%d records, %s span, %d errors, %d connections" % (
            stats.record_count, duration, stats.error_count, stats.connection_count,
        )
