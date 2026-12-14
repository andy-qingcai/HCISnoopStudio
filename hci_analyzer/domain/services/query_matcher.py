"""Execute LogQuery against a columnar RecordIndexView.

Design notes
------------
* Text search runs over the concatenated summary pool with a bytes regex
  (C-level scan) and maps match offsets back to record indices via bisect.
  Multiple terms are intersected with a linear two-pointer merge.
* Structured conditions are applied in a single Python loop with all lookups
  and option flags hoisted out of the loop body.
* Deep search is an optional second pass over the candidates; the caller
  supplies a callback that inspects the raw payload (mmap-backed).
"""
from __future__ import annotations

import bisect
import re
import time
from array import array
from typing import Callable, Iterable, Optional, Sequence, Set

from ..model.enums import PacketCategory, SortKey
from ..model.query import LogQuery, QueryResult
from ..ports import CancelCheck, RecordIndexView

DeepCheck = Callable[[int], bool]


class QueryMatcher:
    def __init__(self, connections: Iterable = ()):
        self._connections = tuple(connections)

    # -- public ---------------------------------------------------------
    def execute(
        self,
        index: RecordIndexView,
        query: LogQuery,
        deep_check: Optional[DeepCheck] = None,
        cancelled: Optional[CancelCheck] = None,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> QueryResult:
        start = time.perf_counter()
        n = index.record_count
        empty = array("I")

        if n == 0:
            return QueryResult(empty, 0, _elapsed_ms(start))

        if (query.is_empty and query.sort is SortKey.INDEX
                and not query.descending):
            # Lazy result: page 0 of a huge log must not materialize 20M hits.
            return QueryResult(range(n), n, _elapsed_ms(start))

        epoch_filter: Optional[Set[int]] = None
        address_hits: Optional[set] = None
        if query.address is not None:
            epoch_filter = self._resolve_address(query.address)
            # Advertising reports have no connection epoch; also match the
            # address text that summaries now carry.
            text_hits = _text_hits(index.summary_pool, index.summary_offsets,
                                   str(query.address), cancelled)
            if text_hits is None:
                return QueryResult(empty, 0, _elapsed_ms(start), cancelled=True)
            address_hits = set(text_hits) if text_hits else set()
            if not epoch_filter and not address_hits:
                return QueryResult(empty, 0, _elapsed_ms(start))
        if query.epoch_id is not None:
            if epoch_filter is None:
                epoch_filter = {query.epoch_id}
            else:
                epoch_filter = epoch_filter & {query.epoch_id}
            # An explicit epoch is a hard connection constraint.
            address_hits = None
            if not epoch_filter:
                return QueryResult(empty, 0, _elapsed_ms(start))

        time_lo, time_hi = 0, n
        if query.time_range is not None and getattr(
                index, "timestamps_monotonic", False):
            bounds = query.time_range
            base_ns = index.timestamps_ns[0] if n else 0
            if bounds.start_ns is not None:
                start_value = bounds.start_ns + (
                    base_ns if bounds.start_relative else 0)
                time_lo = bisect.bisect_left(index.timestamps_ns, start_value)
            if bounds.end_ns is not None:
                end_value = bounds.end_ns + (
                    base_ns if bounds.end_relative else 0)
                time_hi = bisect.bisect_left(index.timestamps_ns, end_value)
            if time_lo >= time_hi:
                return QueryResult(empty, 0, _elapsed_ms(start))

        candidates: Iterable[int]
        if query.text_terms:
            hits: Optional[array] = None
            for term in query.text_terms:
                term_hits = _text_hits(index.summary_pool, index.summary_offsets,
                                       term, cancelled)
                if term_hits is None:
                    return QueryResult(empty, 0, _elapsed_ms(start),
                                       cancelled=True)
                if hits is None:
                    hits = term_hits
                else:
                    hits = _intersect(hits, term_hits)
                if not hits:
                    break
            if not hits:
                return QueryResult(empty, 0, _elapsed_ms(start),
                                   cancelled=_is_cancelled(cancelled))
            if time_lo or time_hi < n:
                left = bisect.bisect_left(hits, time_lo)
                right = bisect.bisect_left(hits, time_hi)
                hits = hits[left:right]
            candidates = hits
        else:
            candidates = range(time_lo, time_hi)

        cats = query.categories
        direction = query.direction.value if query.direction is not None else None
        handle = query.handle
        status_pred = query.status
        time_range = query.time_range
        time_relative = query.time_relative
        base_ns = index.timestamps_ns[0]
        length_min = query.length_min
        length_max = query.length_max
        truncated = query.truncated
        opcode = query.opcode
        event_code = query.event_code
        att_opcode = query.att_opcode
        subtype = query.subtype
        cid = query.cid
        epoch_id = query.epoch_id
        att_handle = query.att_handle
        att_handle_max = query.att_handle_max
        need_att = query.att_only
        uuid_short = (query.gatt_uuid.exact_short
                      if query.gatt_uuid is not None
                      and query.gatt_uuid.exact_short is not None else None)

        categories = index.categories
        subtypes = index.subtypes
        statuses = index.statuses
        handles = index.handles
        att_handles = index.att_handles
        uuid16s = index.uuid16s
        service_uuid16s = index.service_uuid16s
        cids = index.cids
        lengths = index.lengths
        orig_lengths = index.orig_lengths
        timestamps = index.timestamps_ns
        epoch_ids = index.epoch_ids
        flags = index.flags
        packet_types = index.packet_types

        out = array("I")
        append = out.append
        candidate_total = len(candidates) if hasattr(candidates, "__len__") else n
        check_cancel = cancelled is not None and n > 200_000
        for count, i in enumerate(candidates):
            if (count & 0x3FFFF) == 0:
                if progress is not None:
                    progress(count, candidate_total)
                if check_cancel and cancelled():
                    return QueryResult(out, len(out), _elapsed_ms(start),
                                       cancelled=True)

            if epoch_filter is not None:
                if epoch_ids[i] not in epoch_filter:
                    if address_hits is None or i not in address_hits:
                        continue
            if cats and categories[i] not in cats:
                continue
            if direction is not None and (flags[i] & 0x01) != direction:
                continue
            if handle is not None and handles[i] != handle:
                continue
            if need_att and categories[i] != PacketCategory.ACL_ATT:
                continue
            if att_handle is not None:
                ah = att_handles[i]
                if ah < att_handle:
                    continue
                if att_handle_max is not None and ah > att_handle_max:
                    continue
            if (uuid_short is not None
                    and uuid16s[i] != uuid_short
                    and service_uuid16s[i] != uuid_short):
                continue
            if status_pred is not None:
                s = statuses[i]
                if s < 0 or not status_pred.matches(s):
                    continue
            if time_range is not None:
                if not time_range.contains(timestamps[i], base_ns):
                    continue
            if length_min is not None and lengths[i] < length_min:
                continue
            if length_max is not None and lengths[i] > length_max:
                continue
            if truncated is not None:
                if (lengths[i] < orig_lengths[i]) != truncated:
                    continue
            if opcode is not None:
                if packet_types[i] != 0x01 or subtypes[i] != opcode:
                    continue
            if event_code is not None:
                if packet_types[i] != 0x04 or subtypes[i] != event_code:
                    continue
            if att_opcode is not None:
                if categories[i] != PacketCategory.ACL_ATT or subtypes[i] != att_opcode:
                    continue
            if subtype is not None and subtypes[i] != subtype:
                continue
            if cid is not None and cids[i] != cid:
                continue
            append(i)

        if query.needs_payload and deep_check is None:
            raise ValueError("query requires payload inspection but no checker was supplied")

        deep_scanned = 0
        if query.needs_payload and deep_check is not None and out:
            filtered = array("I")
            for count, i in enumerate(out):
                if (count & 0x7FFF) == 0:
                    if progress is not None:
                        progress(count, len(out))
                if (count & 0x7FFF) == 0 and cancelled is not None and cancelled():
                    return QueryResult(filtered, len(filtered), _elapsed_ms(start),
                                       deep_scanned=deep_scanned, cancelled=True)
                deep_scanned += 1
                if deep_check(i):
                    filtered.append(i)
            out = filtered

        if query.sort is not SortKey.INDEX:
            out = _sort_indices(index, out, query.sort.value, query.descending)
        elif query.descending:
            out = array("I", reversed(out))

        return QueryResult(out, len(out), _elapsed_ms(start),
                           deep_scanned=deep_scanned)

    # -- address resolution --------------------------------------------
    def _resolve_address(self, address_filter) -> Set[int]:
        result = set()
        for epoch in self._connections:
            if epoch.address is not None and address_filter.matches(epoch.address):
                result.add(epoch.epoch_id)
        return result


def _elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000.0


def _is_cancelled(cancelled: Optional[CancelCheck]) -> bool:
    return bool(cancelled is not None and cancelled())


_TEXT_CHUNK = 8 * 1024 * 1024


def _text_hits(pool, offsets: Sequence[int], term: str,
               cancelled: Optional[CancelCheck] = None):
    """Return sorted record indices whose summary contains ``term``.

    Scans in chunks so a stale multi-GB search can be cancelled instead of
    blocking the worker on one C-level regex call.
    """
    term = term.strip()
    if not term or not pool:
        return array("I")
    encoded = term.encode("utf-8")
    try:
        pattern = re.compile(re.escape(encoded), re.IGNORECASE)
    except re.error:
        return array("I")
    if cancelled is not None and cancelled():
        return None
    hits = array("I")
    append = hits.append
    last = -1
    total = len(pool)
    overlap = max(0, len(encoded) - 1)

    def scan(start: int, end: int) -> None:
        nonlocal last
        for match in pattern.finditer(pool, start, end):
            idx = bisect.bisect_right(offsets, match.start()) - 1
            if idx < 0 or idx >= len(offsets) - 1:
                continue
            # Reject matches that straddle a record boundary.
            if match.end() > offsets[idx + 1]:
                continue
            if idx != last:
                append(idx)
                last = idx

    if total <= _TEXT_CHUNK:
        scan(0, total)
        return hits
    start = 0
    while start < total:
        if cancelled is not None and cancelled():
            return None
        end = min(total, start + _TEXT_CHUNK + overlap)
        scan(start, end)
        start += _TEXT_CHUNK
    return hits


def _intersect(a: array, b: array) -> array:
    out = array("I")
    append = out.append
    i = j = 0
    la, lb = len(a), len(b)
    while i < la and j < lb:
        va, vb = a[i], b[j]
        if va == vb:
            append(va)
            i += 1
            j += 1
        elif va < vb:
            i += 1
        else:
            j += 1
    return out


def _sort_indices(index: RecordIndexView, indices: array, sort_key: int, descending: bool) -> array:
    if sort_key == SortKey.TIME:
        source = index.timestamps_ns
    elif sort_key == SortKey.LENGTH:
        source = index.lengths
    else:  # STATUS
        source = index.statuses
    ordered = sorted(indices, key=source.__getitem__, reverse=descending)
    return array("I", ordered)
