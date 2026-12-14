"""Accumulate CaptureStatistics during indexing (single pass)."""
from __future__ import annotations

from collections import Counter
from typing import Dict, List, Tuple

from ..model.enums import PacketCategory
from ..model.record import RecordFacts
from ..model.statistics import CaptureStatistics
from . import tables


class StatisticsAccumulator:
    def __init__(self) -> None:
        self._category: Counter = Counter()
        self._commands: Counter = Counter()
        self._events: Counter = Counter()
        self._att: Counter = Counter()
        self._errors_by_kind: Counter = Counter()
        self._errors = 0
        self._status_records = 0
        self._bytes_included = 0
        self._bytes_original = 0
        self._length_anomalies = 0
        self._truncated = 0
        self._first_ns = None
        self._last_ns = None
        self._records = 0

    def observe(self, facts: RecordFacts, included_length: int,
                original_length: int, ts_ns: int) -> None:
        self._records += 1
        self._category[facts.category] += 1
        self._bytes_included += included_length
        self._bytes_original += original_length
        if included_length > original_length:
            self._length_anomalies += 1
        if included_length < original_length:
            self._truncated += 1
        if self._first_ns is None or ts_ns < self._first_ns:
            self._first_ns = ts_ns
        if self._last_ns is None or ts_ns > self._last_ns:
            self._last_ns = ts_ns
        if facts.status >= 0:
            self._status_records += 1
            if facts.status > 0:
                self._errors += 1
                self._errors_by_kind[_error_label(facts)] += 1
        if facts.category is PacketCategory.COMMAND and facts.subtype_name:
            self._commands[facts.subtype_name] += 1
        elif facts.category is PacketCategory.EVENT and facts.subtype_name:
            self._events[facts.subtype_name] += 1
        elif facts.category is PacketCategory.ACL_ATT and facts.subtype_name:
            self._att[facts.subtype_name] += 1

    def build(
        self,
        skipped_records: int,
        out_of_order: int,
        total_drops: int,
        connection_count: int,
    ) -> CaptureStatistics:
        def top(counter: Counter) -> Tuple[Tuple[str, int], ...]:
            return tuple(counter.most_common(10))

        return CaptureStatistics(
            record_count=self._records,
            bytes_included=self._bytes_included,
            bytes_original=self._bytes_original,
            first_ns=self._first_ns or 0,
            last_ns=self._last_ns or 0,
            skipped_records=skipped_records,
            out_of_order_timestamps=out_of_order,
            length_anomalies=self._length_anomalies,
            truncated_records=self._truncated,
            total_drops=total_drops,
            category_counts=tuple(
                sorted(self._category.items(), key=lambda item: int(item[0]))
            ),
            error_count=self._errors,
            status_count=self._status_records,
            connection_count=connection_count,
            top_commands=top(self._commands),
            top_events=top(self._events),
            top_att=top(self._att),
            top_errors=top(self._errors_by_kind),
        )


def _error_label(facts: RecordFacts) -> str:
    status = facts.status
    if facts.category is PacketCategory.ACL_ATT:
        name = tables.att_error_name(status)
    elif facts.category is PacketCategory.ACL_SMP:
        name = tables.smp_error_name(status)
    else:
        name = tables.status_name(status)
    where = facts.subtype_name or facts.category.name
    return "0x%02X (%s) · %s" % (status, name, where)
