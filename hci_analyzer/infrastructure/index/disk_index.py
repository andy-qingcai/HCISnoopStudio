"""Disk-backed column index for very large captures.

The in-memory index costs ~60 MB per million records plus summaries.  For
hundreds of MB / GB logs that is too much, so this module streams each column
to a temp file in fixed-size chunks, then mmaps the files read-only.  Query
code sees the same ``RecordIndexView`` interface (memoryview casts behave like
sequences), so the matcher/export/detail paths are unchanged.

Trade-off: writes ~1 GB temp data for ~10M records and the OS page cache does
the caching; process RSS stays bounded by touched pages instead of allocating
all columns up front.
"""
from __future__ import annotations

import mmap
import os
import shutil
import tempfile
from array import array
from typing import Optional

from ...domain.model.enums import PacketCategory, TimeBase
from ...domain.model.record import RecordFacts, RecordHeader
from .record_index import SubtypeNameResolver, _IndexViewMixin

_CHUNK = 100_000
_POOL_CHUNK = 1 << 20

_COLUMNS = {
    "categories": "B",
    "subtypes": "i",
    "statuses": "h",
    "handles": "h",
    "att_handles": "i",
    "uuid16s": "i",
    "service_uuid16s": "i",
    "cids": "i",
    "lengths": "I",
    "orig_lengths": "I",
    "timestamps_ns": "Q",
    "epoch_ids": "i",
    "packet_types": "B",
    "flags": "I",
    "drops": "I",
    "time_bases": "B",
    "summary_offsets": "Q",
}


class _Column:
    __slots__ = ("path", "fmt", "buf", "handle", "chunk")

    def __init__(self, path: str, fmt: str, chunk: int = _CHUNK) -> None:
        self.path = path
        self.fmt = fmt
        self.chunk = chunk
        self.buf = array(fmt)
        self.handle = open(path, "wb")

    def append(self, value: int) -> None:
        self.buf.append(value)
        if len(self.buf) >= self.chunk:
            self.flush()

    def flush(self) -> None:
        if self.buf:
            self.buf.tofile(self.handle)
            self.buf = array(self.fmt)

    def finish(self) -> None:
        self.flush()
        self.handle.flush()
        self.handle.close()

    def abort(self) -> None:
        try:
            self.handle.close()
        except Exception:
            pass


class DiskRecordIndexBuilder:
    def __init__(self, name_resolver: Optional[SubtypeNameResolver] = None) -> None:
        self._dir = tempfile.mkdtemp(prefix="hci_idx_")
        self._columns = {
            name: _Column(os.path.join(self._dir, name + ".bin"), fmt)
            for name, fmt in _COLUMNS.items()
        }
        self._pool_path = os.path.join(self._dir, "summary_pool.bin")
        self._pool = open(self._pool_path, "wb")
        self._pool_buf = bytearray()
        self._pool_pos = 0
        self._name_resolver = name_resolver
        self._timestamp_inferred = False
        self._last_ts_ns = 0
        self._out_of_order = 0
        self._count = 0
        self._closed = False

    @property
    def count(self) -> int:
        return self._count

    @property
    def out_of_order(self) -> int:
        return self._out_of_order

    def append(self, header: RecordHeader, packet_type: int,
               facts: RecordFacts, epoch_id: int = -1) -> None:
        ts = header.timestamp
        if self._count and ts.utc_ns < self._last_ts_ns:
            self._out_of_order += 1
        self._last_ts_ns = ts.utc_ns
        if ts.inferred:
            self._timestamp_inferred = True

        cols = self._columns
        cols["categories"].append(int(facts.category))
        cols["subtypes"].append(int(facts.subtype))
        cols["statuses"].append(int(facts.status))
        cols["handles"].append(int(facts.handle))
        cols["att_handles"].append(int(facts.att_handle))
        cols["uuid16s"].append(int(facts.uuid16))
        cols["service_uuid16s"].append(int(facts.service_uuid16))
        cols["cids"].append(int(facts.cid))
        cols["lengths"].append(int(header.included_length))
        cols["orig_lengths"].append(int(header.original_length))
        cols["timestamps_ns"].append(int(ts.utc_ns))
        cols["epoch_ids"].append(int(epoch_id))
        cols["packet_types"].append(int(packet_type))
        cols["flags"].append(int(header.flags.raw))
        cols["drops"].append(int(header.flags.drops))
        cols["time_bases"].append(int(ts.time_base))

        encoded = facts.summary.encode("utf-8", "replace")
        cols["summary_offsets"].append(self._pool_pos)
        self._pool_buf += encoded
        self._pool_pos += len(encoded)
        self._count += 1
        if len(self._pool_buf) >= _POOL_CHUNK:
            self._pool.write(self._pool_buf)
            self._pool_buf = bytearray()

    def build(self) -> "MmapRecordIndex":
        if self._closed:
            raise RuntimeError("builder already closed")
        if self._pool_buf:
            self._pool.write(self._pool_buf)
            self._pool_buf = bytearray()
        self._columns["summary_offsets"].append(self._pool_pos)
        for column in self._columns.values():
            column.finish()
        self._pool.close()
        self._closed = True
        return MmapRecordIndex(
            self._dir,
            self._count,
            timestamp_inferred=self._timestamp_inferred,
            timestamps_monotonic=self._out_of_order == 0,
            name_resolver=self._name_resolver,
        )

    def abort(self) -> None:
        if self._closed:
            return
        self._closed = True
        for column in self._columns.values():
            column.abort()
        try:
            self._pool.close()
        except Exception:
            pass
        shutil.rmtree(self._dir, ignore_errors=True)


class MmapRecordIndex(_IndexViewMixin):
    def __init__(self, directory: str, count: int,
                 timestamp_inferred: bool = False,
                 timestamps_monotonic: bool = False,
                 name_resolver: Optional[SubtypeNameResolver] = None) -> None:
        self._dir = directory
        self._handles = []
        self._views = []
        self._count = count
        self.timestamp_inferred = timestamp_inferred
        self.timestamps_monotonic = timestamps_monotonic
        self._name_resolver = name_resolver
        for name, fmt in _COLUMNS.items():
            setattr(self, name, self._load(name + ".bin", fmt))
        self.summary_pool = self._load_bytes("summary_pool.bin")

    @property
    def record_count(self) -> int:
        return self._count

    def _load(self, name: str, fmt: str):
        path = os.path.join(self._dir, name)
        if os.path.getsize(path) == 0:
            return array(fmt)
        handle = open(path, "rb")
        try:
            mm = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:
            handle.close()
            return array(fmt)
        view = memoryview(mm).cast(fmt)
        self._handles.append((handle, mm))
        self._views.append(view)
        return view

    def _load_bytes(self, name: str):
        path = os.path.join(self._dir, name)
        if os.path.getsize(path) == 0:
            return b""
        handle = open(path, "rb")
        mm = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        self._handles.append((handle, mm))
        return mm

    def close(self) -> None:
        if not self._dir:
            return
        for view in self._views:
            try:
                view.release()
            except Exception:
                pass
        self._views = []
        for handle, mm in self._handles:
            try:
                mm.close()
            except Exception:
                pass
            try:
                handle.close()
            except Exception:
                pass
        self._handles = []
        shutil.rmtree(self._dir, ignore_errors=True)
        self._dir = ""
