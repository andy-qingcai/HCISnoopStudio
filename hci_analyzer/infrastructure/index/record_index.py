"""Columnar record index and its builder.

The index is the memory-efficient representation of the ordered record
collection in the Capture aggregate.  It stores one array per field; query
services scan those arrays without allocating a value object per record.
"""
from __future__ import annotations

from array import array
from typing import Callable, Optional, Sequence

from ...domain.model.enums import PacketCategory, TimeBase
from ...domain.model.record import RecordFacts, RecordHeader
from ...domain.model.values import NO_CID, NO_HANDLE, NO_STATUS, Timestamp
from ...domain.ports import RecordIndexView
from .text_pool import TextPool

SubtypeNameResolver = Callable[[int, int], str]


class _IndexViewMixin:
    """Shared summary/header/facts projection for in-memory and mmap indexes."""

    def summary_at(self, index: int) -> str:
        start = self.summary_offsets[index]
        end = self.summary_offsets[index + 1]
        return self.summary_pool[start:end].decode("utf-8", "replace")

    def header_at(self, index: int) -> RecordHeader:
        from ...domain.model.values import RecordFlags

        time_base = TimeBase(self.time_bases[index])
        unix_us = self.timestamps_ns[index] // 1000
        if time_base is TimeBase.YEAR_ZERO:
            from ..btsnoop.timestamp import BTSNOOP_EPOCH_US
            raw_us = unix_us + BTSNOOP_EPOCH_US
        else:
            raw_us = unix_us
        ts = Timestamp(
            raw_us=raw_us,
            utc_ns=self.timestamps_ns[index],
            time_base=time_base,
            inferred=self.timestamp_inferred,
        )
        flags = RecordFlags.from_raw(self.flags[index], self.drops[index])
        return RecordHeader(
            original_length=self.orig_lengths[index],
            included_length=self.lengths[index],
            flags=flags,
            timestamp=ts,
        )

    def facts_at(self, index: int) -> RecordFacts:
        cat = self.categories[index]
        sub = self.subtypes[index]
        name = ""
        if self._name_resolver is not None:
            name = self._name_resolver(cat, sub)
        return RecordFacts(
            category=PacketCategory(cat),
            subtype=sub,
            subtype_name=name,
            status=self.statuses[index],
            handle=self.handles[index],
            att_handle=self.att_handles[index],
            uuid16=self.uuid16s[index],
            service_uuid16=self.service_uuid16s[index],
            cid=self.cids[index],
            summary=self.summary_at(index),
        )


class ColumnarRecordIndex(_IndexViewMixin):
    """Read-only view over the arrays produced by RecordIndexBuilder."""

    def __init__(
        self,
        categories: array,
        subtypes: array,
        statuses: array,
        handles: array,
        att_handles: array,
        uuid16s: array,
        service_uuid16s: array,
        cids: array,
        lengths: array,
        orig_lengths: array,
        timestamps_ns: array,
        epoch_ids: array,
        packet_types: array,
        flags: array,
        drops: array,
        time_bases: array,
        summary_pool: bytes,
        summary_offsets: array,
        timestamp_inferred: bool = False,
        timestamps_monotonic: bool = False,
        name_resolver: Optional[SubtypeNameResolver] = None,
    ) -> None:
        self.categories = categories
        self.subtypes = subtypes
        self.statuses = statuses
        self.handles = handles
        self.att_handles = att_handles
        self.uuid16s = uuid16s
        self.service_uuid16s = service_uuid16s
        self.cids = cids
        self.lengths = lengths
        self.orig_lengths = orig_lengths
        self.timestamps_ns = timestamps_ns
        self.epoch_ids = epoch_ids
        self.packet_types = packet_types
        self.flags = flags
        self.drops = drops
        self.time_bases = time_bases
        self.summary_pool = summary_pool
        self.summary_offsets = summary_offsets
        self.timestamp_inferred = timestamp_inferred
        self.timestamps_monotonic = timestamps_monotonic
        self._name_resolver = name_resolver

    @property
    def record_count(self) -> int:
        return len(self.categories)

class RecordIndexBuilder:
    """Accumulates records during indexing, then freezes into an index."""

    def __init__(self, name_resolver: Optional[SubtypeNameResolver] = None) -> None:
        self._categories = array("B")
        self._subtypes = array("i")
        self._statuses = array("h")
        self._handles = array("h")
        self._att_handles = array("i")
        self._uuid16s = array("i")
        self._service_uuid16s = array("i")
        self._cids = array("i")
        self._lengths = array("I")
        self._orig_lengths = array("I")
        self._timestamps_ns = array("Q")
        self._epoch_ids = array("i")
        self._packet_types = array("B")
        self._flags = array("I")
        self._drops = array("I")
        self._time_bases = array("B")
        self._pool = TextPool()
        self._name_resolver = name_resolver
        self._timestamp_inferred = False
        self._last_ts_ns = 0
        self._out_of_order = 0

    @property
    def count(self) -> int:
        return len(self._categories)

    @property
    def out_of_order(self) -> int:
        return self._out_of_order

    def append(
        self,
        header: RecordHeader,
        packet_type: int,
        facts: RecordFacts,
        epoch_id: int = -1,
    ) -> None:
        ts = header.timestamp
        if self._timestamps_ns and ts.utc_ns < self._last_ts_ns:
            self._out_of_order += 1
        self._last_ts_ns = ts.utc_ns
        if ts.inferred:
            self._timestamp_inferred = True

        self._categories.append(int(facts.category))
        self._subtypes.append(int(facts.subtype))
        self._statuses.append(int(facts.status))
        self._handles.append(int(facts.handle))
        self._att_handles.append(int(facts.att_handle))
        self._uuid16s.append(int(facts.uuid16))
        self._service_uuid16s.append(int(facts.service_uuid16))
        self._cids.append(int(facts.cid))
        self._lengths.append(int(header.included_length))
        self._orig_lengths.append(int(header.original_length))
        self._timestamps_ns.append(int(ts.utc_ns))
        self._epoch_ids.append(int(epoch_id))
        self._packet_types.append(int(packet_type))
        self._flags.append(int(header.flags.raw))
        self._drops.append(int(header.flags.drops))
        self._time_bases.append(int(ts.time_base))
        self._pool.append(facts.summary)

    def build(self) -> ColumnarRecordIndex:
        pool, offsets = self._pool.freeze()
        return ColumnarRecordIndex(
            categories=self._categories,
            subtypes=self._subtypes,
            statuses=self._statuses,
            handles=self._handles,
            att_handles=self._att_handles,
            uuid16s=self._uuid16s,
            service_uuid16s=self._service_uuid16s,
            cids=self._cids,
            lengths=self._lengths,
            orig_lengths=self._orig_lengths,
            timestamps_ns=self._timestamps_ns,
            epoch_ids=self._epoch_ids,
            packet_types=self._packet_types,
            flags=self._flags,
            drops=self._drops,
            time_bases=self._time_bases,
            summary_pool=pool,
            summary_offsets=offsets,
            timestamp_inferred=self._timestamp_inferred,
            timestamps_monotonic=self._out_of_order == 0,
            name_resolver=self._name_resolver,
        )
