"""QueryRecords use case: execute a LogQuery, return one page of display rows."""
from __future__ import annotations

from typing import Callable, List, Optional

from ..domain.model.enums import PacketCategory
from ..domain.services import tables
from ..domain.model.query import LogQuery, QueryResult
from ..domain.ports import CancelCheck
from .dto import PageResult, RecordRow, handle_label, packet_type_label, status_label
from .payload_filter import RecordPayloadFilter
from .session import CaptureSession
from .timefmt import format_relative, format_time


class QueryRecords:
    def __init__(self, session: CaptureSession) -> None:
        self.session = session

    def execute_result(
        self,
        query: LogQuery,
        cancelled: Optional[CancelCheck] = None,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> QueryResult:
        capture = self.session.capture
        deep_check = (RecordPayloadFilter(self.session, query)
                      if query.needs_payload else None)
        result = self.session.matcher.execute(
            capture.index, query, deep_check=deep_check,
            cancelled=cancelled, progress=progress)
        self.session.query = query
        self.session.result = result
        return result

    def execute(
        self,
        query: LogQuery,
        page: int = 0,
        page_size: int = 1000,
        time_style: str = "utc",
        cancelled: Optional[CancelCheck] = None,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> PageResult:
        result = self.execute_result(query, cancelled=cancelled, progress=progress)
        return self.page(result, page, page_size, time_style)

    def rows_for(self, result: QueryResult, offset: int, limit: int,
                 time_style: str = "utc") -> List[RecordRow]:
        offset = max(0, int(offset))
        limit = max(0, int(limit))
        indices = result.indices[offset:offset + limit]
        base_ns = self.session.base_ns
        return [self._row(i, base_ns, time_style) for i in indices]

    def page(self, result: QueryResult, page: int, page_size: int,
             time_style: str) -> PageResult:
        total = result.total
        page_size = max(1, int(page_size))
        page_count = 1 if total <= 0 else (total + page_size - 1) // page_size
        page = max(0, min(int(page), page_count - 1))
        start = page * page_size
        indices = result.indices[start:start + page_size]
        base_ns = self.session.base_ns
        rows = [self._row(i, base_ns, time_style) for i in indices]
        return PageResult(
            rows=rows,
            total=total,
            page=page,
            page_size=page_size,
            elapsed_ms=result.elapsed_ms,
            cancelled=result.cancelled,
        )

    def _row(self, i: int, base_ns: int, time_style: str) -> RecordRow:
        index = self.session.capture.index
        ts = index.timestamps_ns[i]
        category = PacketCategory(index.categories[i])
        flags = index.flags[i]
        return RecordRow(
            index=i,
            source_file=self.session.repository.source_label(
                self.session.capture, i),
            time_ns=ts,
            time_text=format_time(ts, time_style),
            rel_text=format_relative(ts, base_ns),
            direction="TX" if (flags & 1) == 0 else "RX",
            packet_type=packet_type_label(index.packet_types[i]),
            category=category,
            subtype=tables.subtype_name(int(category), index.subtypes[i]),
            summary=index.summary_at(i),
            handle=handle_label(index.handles[i]),
            att_handle=handle_label(index.att_handles[i]),
            status=status_label(index.statuses[i]),
            length=index.lengths[i],
            truncated=index.lengths[i] < index.orig_lengths[i],
        )
