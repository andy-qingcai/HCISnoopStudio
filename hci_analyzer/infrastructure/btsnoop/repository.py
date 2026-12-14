"""btsnoop CaptureRepository implementation.

Opening a capture performs a single streaming pass:
  raw record -> timestamp normalization -> shallow decode -> connection epoch
  -> columnar index + statistics.
Payload bytes stay in the mmap and are read on demand.
"""
from __future__ import annotations

import os
from array import array
from typing import Optional

from ...domain.errors import CaptureOpenError, OperationCancelled
from ...domain.model.capture import Capture
from ...domain.model.record import RecordHeader
from ...domain.model.values import CaptureId, RecordFlags
from ...domain.ports import CancelCheck, ProgressCallback
from ...domain.services.connections import ConnectionResolver
from ...domain.services.decoder import ShallowDecoder
from ...domain.services.summarizer import StatisticsAccumulator
from ...domain.services import tables
from ...domain.model.enums import DatalinkType, TimeBase
from ..index.record_index import RecordIndexBuilder
from .btsnooz import prepare_capture
from .reader import BtsnoopReader, infer_packet_type
from .timestamp import normalize_timestamp

_PROGRESS_EVERY = 5000


class BtsnoopCaptureRepository:
    def __init__(self) -> None:
        self._reader: Optional[BtsnoopReader] = None
        self._offsets = array("Q")
        self._capture: Optional[Capture] = None
        self._temp_path: Optional[str] = None
        self._delegate = None
        self.dedupe = True
        self.index_mode = os.environ.get("HCI_INDEX_MODE", "auto")
        self.disk_threshold = int(
            os.environ.get("HCI_DISK_THRESHOLD_MB", "200")) * 1024 * 1024

    # -- CaptureRepository port ---------------------------------------
    def open(
        self,
        path: str,
        progress: Optional[ProgressCallback] = None,
        cancelled: Optional[CancelCheck] = None,
    ) -> Capture:
        self.close()
        original_path = os.path.abspath(path)
        if os.path.isdir(original_path) or original_path.lower().endswith((".zip", ".gz")):
            from .folder import FolderCaptureRepository

            folder = FolderCaptureRepository(
                dedupe=self.dedupe,
                index_mode=self.index_mode,
                disk_threshold=self.disk_threshold)
            self._delegate = folder
            try:
                return folder.open(original_path, progress=progress,
                                   cancelled=cancelled)
            except Exception:
                self._delegate = None
                raise
        try:
            actual_path, snooz_note, temp_path = prepare_capture(original_path)
            self._temp_path = temp_path
            os.stat(original_path)
        except OSError as exc:
            self.close()
            raise CaptureOpenError("cannot open %s: %s" % (original_path, exc))
        reader = BtsnoopReader(actual_path)
        try:
            header = reader.open()
        except Exception:
            self.close()
            raise
        self._reader = reader
        stat = os.stat(reader.path)

        total_estimate = -1
        if os.path.getsize(reader.path) >= 32 * 1024 * 1024:
            total_estimate = reader.estimate_records()
        use_disk = (self.index_mode == "disk"
                    or (self.index_mode == "auto"
                        and os.path.getsize(reader.path) >= self.disk_threshold))
        if use_disk:
            from ..index.disk_index import DiskRecordIndexBuilder
            builder = DiskRecordIndexBuilder(name_resolver=tables.subtype_name)
        else:
            builder = RecordIndexBuilder(name_resolver=tables.subtype_name)
        decoder = ShallowDecoder()
        resolver = ConnectionResolver()
        stats = StatisticsAccumulator()
        offsets = array("Q")
        max_drops = 0
        type_fallbacks = 0
        first_time_base = None
        mixed_time_bases = False

        try:
            for raw in reader.iter_records():
                ts = normalize_timestamp(raw.ts_us, stat.st_mtime_ns)
                if first_time_base is None:
                    first_time_base = ts.time_base
                elif ts.time_base is not first_time_base:
                    mixed_time_bases = True
                flags = RecordFlags.from_raw(raw.flags, raw.drops)
                record_header = RecordHeader(
                    original_length=raw.original_length,
                    included_length=raw.included_length,
                    flags=flags,
                    timestamp=ts,
                )
                packet_type = infer_packet_type(header.datalink, raw)
                payload = reader.read_bytes(raw, include_type_byte=False)
                if (header.datalink == DatalinkType.HCI_H4
                        and packet_type not in (1, 2, 3, 4, 5, 0xF0, 0xF1, 0xFF)):
                    # Some writers declare H4 but omit the type indicator.
                    packet_type = infer_packet_type(DatalinkType.HCI_H1, raw)
                    payload = reader.read_bytes(raw, include_type_byte=True)
                    type_fallbacks += 1
                facts = decoder.analyze(packet_type, payload)
                epoch_from_event = resolver.observe(raw.index, packet_type, payload)
                epoch_id = (epoch_from_event if epoch_from_event is not None
                            else resolver.epoch_for_handle(facts.handle))
                if epoch_id < 0 and facts.handle >= 0 and (
                        facts.category.is_acl
                        or facts.category.name in ("SCO", "ISO")):
                    epoch_id = resolver.ensure_epoch(raw.index, facts.handle)
                builder.append(record_header, packet_type, facts, epoch_id)
                stats.observe(facts, raw.included_length, raw.original_length, ts.utc_ns)
                offsets.append(raw.data_offset)
                max_drops = max(max_drops, raw.drops)

                if raw.index and raw.index % _PROGRESS_EVERY == 0:
                    if progress is not None:
                        progress("index", raw.index, total_estimate)
                    if cancelled is not None and cancelled():
                        raise OperationCancelled("indexing cancelled")
        except OperationCancelled:
            abort = getattr(builder, "abort", None)
            if abort is not None:
                abort()
            self.close()
            raise
        except Exception:
            abort = getattr(builder, "abort", None)
            if abort is not None:
                abort()
            self.close()
            raise

        index = builder.build()
        self._offsets = offsets
        notes = list(reader.notes)
        notes.append("index: %s" % ("disk-backed mmap" if use_disk else "in-memory"))
        if snooz_note:
            notes.append(snooz_note)
        if reader.truncated:
            notes.append("truncated record(s) at end of file: %d skipped" % reader.skipped_records)
        if type_fallbacks:
            notes.append("%d record(s) missing the H4 type byte; inferred from flags"
                         % type_fallbacks)
        if resolver.inferred_count:
            notes.append("%d connection epoch(s) inferred from ACL traffic "
                         "(no Connection Complete in capture)" % resolver.inferred_count)
        if mixed_time_bases:
            notes.append("mixed timestamp conventions detected")
        elif first_time_base is TimeBase.YEAR_ZERO:
            notes.append("timestamps: year-0 based (Android btsnoop)")
        elif first_time_base is TimeBase.UNIX_EPOCH:
            notes.append("timestamps: Unix epoch based (inferred)" if builder.timestamp_inferred
                         else "timestamps: Unix epoch based")
        elif first_time_base is TimeBase.UNKNOWN:
            notes.append("timestamps: unknown/zero")

        capture_id = CaptureId(
            path=original_path,
            size=os.path.getsize(original_path),
            mtime_ns=os.stat(original_path).st_mtime_ns,
            header_fingerprint=reader.fingerprint(),
        )
        capture = Capture(
            id=capture_id,
            header=header,
            index=index,
            statistics=stats.build(
                skipped_records=reader.skipped_records,
                out_of_order=builder.out_of_order,
                total_drops=max_drops,
                connection_count=len(resolver.epochs),
            ),
            connections=tuple(resolver.epochs),
            notes=tuple(notes),
        )
        self._capture = capture
        if progress is not None:
            progress("index", index.record_count, index.record_count)
        return capture

    def read_record_bytes(self, capture: Capture, index: int) -> bytes:
        if self._delegate is not None:
            return self._delegate.read_record_bytes(capture, index)
        if self._reader is None:
            raise RuntimeError("repository is not open")
        if capture is not self._capture:
            raise ValueError("capture does not belong to this repository")
        if not 0 <= index < len(self._offsets):
            raise IndexError("record index out of range: %r" % index)
        length = capture.index.lengths[index]
        return self._reader.read_indexed_bytes(self._offsets[index], length)

    def source_label(self, capture: Capture, index: int) -> str:
        if self._delegate is not None:
            return self._delegate.source_label(capture, index)
        return os.path.basename(capture.id.path)

    def read_payload(self, capture: Capture, index: int) -> bytes:
        """Record bytes without the H4 packet type indicator."""
        if self._delegate is not None:
            return self._delegate.read_payload(capture, index)
        data = self.read_record_bytes(capture, index)
        if self._reader is not None and self._reader.header is not None:
            from ...domain.model.enums import DatalinkType

            if self._reader.header.datalink == DatalinkType.HCI_H4 and data:
                return data[1:]
        return data

    def close(self) -> None:
        if self._delegate is not None:
            try:
                self._delegate.close()
            finally:
                self._delegate = None
        if self._capture is not None:
            closer = getattr(self._capture.index, "close", None)
            if closer is not None:
                try:
                    closer()
                except Exception:
                    pass
            self._capture = None
        if self._reader is not None:
            self._reader.close()
            self._reader = None
        if self._temp_path is not None:
            try:
                os.remove(self._temp_path)
            except OSError:
                pass
            self._temp_path = None
        self._offsets = array("Q")
        self._capture = None
