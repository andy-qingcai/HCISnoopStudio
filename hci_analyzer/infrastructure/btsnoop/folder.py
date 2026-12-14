"""Folder / multi-file capture repository.

Android stores HCI logs in a directory (btsnoop_hci.log, .last, .filtered,
btsnooz_hci.log ...) and bugreports contain several of them.  This module
discovers all capture files under a path (including .zip / .gz and bugreport
text), k-way merges their records by normalized timestamp, removes duplicate
records from rotated logs, and builds ONE columnar index.  Per-record source
metadata maps detail/export reads back to the right mmap'd file.

The shallow decoder and connection resolver run once over the merged stream,
so PSM/GATT handle mappings and connection epochs work across file boundaries.
"""
from __future__ import annotations

import gzip
import hashlib
import heapq
import os
import shutil
import stat as stat_module
import tempfile
import zipfile
import zlib
from array import array
from collections import OrderedDict
from dataclasses import dataclass
from typing import Iterator, List, Optional, Tuple

from ...domain.errors import CaptureOpenError, OperationCancelled, UnsupportedFormatError
from ...domain.model.capture import Capture
from ...domain.model.enums import DatalinkType, TimeBase
from ...domain.model.record import RecordHeader
from ...domain.model.values import CaptureId, CaptureHeader, RecordFlags
from ...domain.ports import CancelCheck, ProgressCallback
from ...domain.services import tables
from ...domain.services.connections import ConnectionResolver
from ...domain.services.decoder import ShallowDecoder
from ...domain.services.summarizer import StatisticsAccumulator
from ..index.record_index import RecordIndexBuilder
from .btsnooz import MAGIC, looks_like_btsnooz, prepare_capture
from .reader import BtsnoopReader, RawRecord, infer_packet_type
from .timestamp import normalize_timestamp

MAX_SOURCE_FILES = 256
MAX_ZIP_MEMBER = 512 * 1024 * 1024
MAX_ZIP_TOTAL = 2 * 1024 * 1024 * 1024
MAX_GZ_OUTPUT = 2 * 1024 * 1024 * 1024
DEDUPE_WINDOW = 100_000
_PROGRESS_EVERY = 5000

_CANDIDATE_NAME_HINTS = ("btsnoop", "btsnooz", "hci", "snoop")
_ZIP_MEMBER_HINTS = ("btsnoop", "btsnooz", "snoop_hci", "bluetooth/logs",
                     "bugreport", ".txt")


@dataclass
class _Source:
    original: str
    actual: str
    reader: BtsnoopReader
    header: CaptureHeader
    mtime_ns: int
    temp_file: Optional[str]
    records: Iterator[RawRecord]
    size: int


class FolderCaptureRepository:
    def __init__(self, dedupe: bool = True, index_mode: str = "auto",
                 disk_threshold: int = 200 * 1024 * 1024) -> None:
        self.dedupe = dedupe
        self.index_mode = index_mode
        self.disk_threshold = disk_threshold
        self._sources: List[_Source] = []
        self._record_source = array("H")
        self._record_offset = array("Q")
        self._capture: Optional[Capture] = None
        self._builder = None
        self._temp_files: List[str] = []
        self._temp_dirs: List[str] = []

    # -- CaptureRepository port ---------------------------------------
    def open(
        self,
        path: str,
        progress: Optional[ProgressCallback] = None,
        cancelled: Optional[CancelCheck] = None,
    ) -> Capture:
        self.close()
        root = os.path.abspath(path)
        try:
            files, discovery_notes, total_size = self._discover(root)
        except OSError as exc:
            raise CaptureOpenError("cannot read %s: %s" % (root, exc))

        if not files:
            self.close()
            raise UnsupportedFormatError(
                "no btsnoop/btsnooz logs found under %s" % root)

        notes: List[str] = []
        notes.extend(discovery_notes)
        skipped = 0
        seen_signatures = set()
        try:
            for original in files:
                if len(self._sources) >= MAX_SOURCE_FILES:
                    notes.append("source limit %d reached; remaining files ignored"
                                 % MAX_SOURCE_FILES)
                    break
                try:
                    signature = _file_signature(original)
                except OSError:
                    skipped += 1
                    continue
                if signature in seen_signatures:
                    notes.append("duplicate file content skipped: %s"
                                 % os.path.basename(original))
                    skipped += 1
                    continue
                seen_signatures.add(signature)
                try:
                    actual, snooz_note, temp_file = prepare_capture(original)
                    if temp_file:
                        self._temp_files.append(temp_file)
                    reader = BtsnoopReader(actual)
                    header = reader.open()
                except Exception as exc:  # noqa: BLE001 - skip non-captures
                    notes.append("skipped %s: %s" % (
                        os.path.basename(original), exc))
                    skipped += 1
                    continue
                if snooz_note:
                    notes.append("%s: %s" % (os.path.basename(original), snooz_note))
                source = _Source(
                    original=original,
                    actual=actual,
                    reader=reader,
                    header=header,
                    mtime_ns=os.stat(actual).st_mtime_ns,
                    temp_file=temp_file,
                    records=reader.iter_records(),
                    size=os.path.getsize(original),
                )
                self._sources.append(source)

            if not self._sources:
                self.close()
                raise UnsupportedFormatError(
                    "no readable btsnoop captures under %s" % root)

            return self._build(root, notes, skipped, total_size, progress, cancelled)
        except Exception:
            self.close()
            raise

    def source_label(self, capture: Capture, index: int) -> str:
        sid = self._record_source[index]
        return os.path.basename(self._sources[sid].original)

    def read_record_bytes(self, capture: Capture, index: int) -> bytes:
        if capture is not self._capture:
            raise ValueError("capture does not belong to this repository")
        if not 0 <= index < len(self._record_offset):
            raise IndexError("record index out of range: %r" % index)
        sid = self._record_source[index]
        offset = self._record_offset[index]
        length = capture.index.lengths[index]
        return self._sources[sid].reader.read_indexed_bytes(offset, length)

    def read_payload(self, capture: Capture, index: int) -> bytes:
        data = self.read_record_bytes(capture, index)
        sid = self._record_source[index]
        header = self._sources[sid].header
        if (header.datalink == DatalinkType.HCI_H4 and data
                and data[0] in (1, 2, 3, 4, 5, 0xF0, 0xF1, 0xFF)):
            return data[1:]
        return data

    def close(self) -> None:
        if self._builder is not None:
            abort = getattr(self._builder, "abort", None)
            if abort is not None:
                abort()
            self._builder = None
        if self._capture is not None:
            closer = getattr(self._capture.index, "close", None)
            if closer is not None:
                try:
                    closer()
                except Exception:
                    pass
            self._capture = None
        for source in self._sources:
            try:
                source.reader.close()
            except Exception:
                pass
        self._sources = []
        for temp in self._temp_files:
            _safe_remove(temp)
        self._temp_files = []
        for directory in self._temp_dirs:
            shutil.rmtree(directory, ignore_errors=True)
        self._temp_dirs = []
        self._record_source = array("H")
        self._record_offset = array("Q")
        self._capture = None

    # -- discovery -----------------------------------------------------
    def _discover(self, root: str) -> Tuple[List[str], List[str], int]:
        notes: List[str] = []
        files: List[str] = []
        total_size = 0
        if os.path.isfile(root):
            candidates = [root]
        else:
            candidates = []
            for directory, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(d for d in dirnames
                                     if not d.startswith("."))
                for name in sorted(filenames):
                    if name.startswith("."):
                        continue
                    candidates.append(os.path.join(directory, name))
        for path in candidates:
            lower = path.lower()
            if lower.endswith(".zip"):
                extracted = self._extract_zip(path, notes)
                files.extend(extracted)
                total_size += os.path.getsize(path)
                continue
            if lower.endswith(".gz"):
                extracted = self._extract_gz(path, notes)
                if extracted:
                    files.append(extracted)
                    total_size += os.path.getsize(path)
                continue
            if _is_candidate(path):
                files.append(path)
                total_size += os.path.getsize(path)
        return files, notes, total_size

    def _extract_zip(self, path: str, notes: List[str]) -> List[str]:
        extracted: List[str] = []
        try:
            with zipfile.ZipFile(path) as archive:
                members = []
                total_uncompressed = 0
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    mode = (info.external_attr >> 16) & 0xFFFF
                    if mode and stat_module.S_ISLNK(mode):
                        continue
                    name = info.filename.lower()
                    if any(hint in name for hint in _ZIP_MEMBER_HINTS):
                        if info.file_size > MAX_ZIP_MEMBER:
                            notes.append("zip member too large skipped: %s"
                                         % info.filename)
                            continue
                        if total_uncompressed + info.file_size > MAX_ZIP_TOTAL:
                            notes.append("zip uncompressed size cap reached: %s"
                                         % os.path.basename(path))
                            break
                        total_uncompressed += info.file_size
                        members.append(info)
                if not members:
                    return []
                tempdir = tempfile.mkdtemp(prefix="hci_zip_")
                self._temp_dirs.append(tempdir)
                used = set()
                for info in members[:MAX_SOURCE_FILES]:
                    base = os.path.basename(info.filename) or "capture"
                    target = os.path.join(tempdir, base)
                    counter = 1
                    while target in used:
                        target = os.path.join(tempdir, "%s_%d" % (base, counter))
                        counter += 1
                    used.add(target)
                    with archive.open(info) as source, open(target, "wb") as dest:
                        shutil.copyfileobj(source, dest)
                    if _is_candidate(target):
                        extracted.append(target)
                notes.append("zip %s: %d member(s)" % (
                    os.path.basename(path), len(extracted)))
        except (zipfile.BadZipFile, OSError) as exc:
            notes.append("skipped zip %s: %s" % (os.path.basename(path), exc))
        return extracted

    def _extract_gz(self, path: str, notes: List[str]) -> Optional[str]:
        try:
            tempdir = tempfile.mkdtemp(prefix="hci_gz_")
            self._temp_dirs.append(tempdir)
            name = os.path.basename(path)
            if name.lower().endswith(".gz"):
                name = name[:-3]
            target = os.path.join(tempdir, name or "capture")
            total = 0
            with gzip.open(path, "rb") as source, open(target, "wb") as dest:
                while True:
                    chunk = source.read(1 << 20)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_GZ_OUTPUT:
                        dest.close()
                        _safe_remove(target)
                        notes.append("skipped gz %s: output exceeds %d MB"
                                     % (os.path.basename(path),
                                        MAX_GZ_OUTPUT // (1024 * 1024)))
                        return None
                    dest.write(chunk)
            if _is_candidate(target):
                notes.append("gz %s: decompressed" % os.path.basename(path))
                return target
            notes.append("skipped gz %s: decompressed content is not HCI"
                         % os.path.basename(path))
        except (OSError, EOFError) as exc:
            notes.append("skipped gz %s: %s" % (os.path.basename(path), exc))
        return None

    # -- merged indexing ----------------------------------------------
    def _build(self, root, notes, skipped, total_size, progress, cancelled) -> Capture:
        use_disk = (self.index_mode == "disk"
                    or (self.index_mode == "auto"
                        and total_size >= self.disk_threshold))
        if use_disk:
            from ..index.disk_index import DiskRecordIndexBuilder
            builder = DiskRecordIndexBuilder(name_resolver=tables.subtype_name)
        else:
            builder = RecordIndexBuilder(name_resolver=tables.subtype_name)
        self._builder = builder
        decoder = ShallowDecoder()
        resolver = ConnectionResolver()
        stats = StatisticsAccumulator()
        record_source = array("H")
        record_offset = array("Q")
        heap: List[tuple] = []
        for sid, source in enumerate(self._sources):
            self._push_next(sid, heap)

        total_estimate = 0
        if total_size >= 32 * 1024 * 1024:
            total_estimate = sum(s.reader.estimate_records()
                                 for s in self._sources)
        else:
            total_estimate = -1
        multi = len(self._sources) > 1
        dedupe = bool(self.dedupe and multi)
        recent: "OrderedDict[tuple, None]" = OrderedDict()
        duplicates = 0
        record_errors = 0
        processed = 0
        max_drops = 0
        first_time_base = None
        mixed_time_bases = False
        type_fallbacks = 0

        def check_cancel() -> None:
            if cancelled is not None and cancelled():
                raise OperationCancelled("indexing cancelled")

        while heap:
            utc_ns, sid, _local, raw, ts = heapq.heappop(heap)
            source = self._sources[sid]
            self._push_next(sid, heap)
            try:
                full = source.reader.read_bytes(raw, include_type_byte=True)
                packet_type = infer_packet_type(source.header.datalink, raw)
                if (source.header.datalink == DatalinkType.HCI_H4
                        and packet_type not in (1, 2, 3, 4, 5, 0xF0, 0xF1, 0xFF)):
                    packet_type = infer_packet_type(DatalinkType.HCI_H1, raw)
                    payload = full
                    type_fallbacks += 1
                elif source.header.datalink == DatalinkType.HCI_H4:
                    payload = full[1:]
                else:
                    payload = full

                if dedupe:
                    key = (ts.utc_ns, raw.flags, raw.original_length,
                           raw.included_length,
                           hashlib.blake2b(full, digest_size=8).digest())
                    if key in recent:
                        duplicates += 1
                        processed += 1
                        if processed % _PROGRESS_EVERY == 0:
                            if progress is not None:
                                progress("index", processed, -1)
                            check_cancel()
                        continue
                    recent[key] = None
                    if len(recent) > DEDUPE_WINDOW:
                        recent.popitem(last=False)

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
                facts = decoder.analyze(packet_type, payload)
                epoch_from_event = resolver.observe(raw.index, packet_type, payload)
                epoch_id = (epoch_from_event if epoch_from_event is not None
                            else resolver.epoch_for_handle(facts.handle))
                if epoch_id < 0 and facts.handle >= 0 and (
                        facts.category.is_acl
                        or facts.category.name in ("SCO", "ISO")):
                    epoch_id = resolver.ensure_epoch(raw.index, facts.handle)
                builder.append(record_header, packet_type, facts, epoch_id)
                stats.observe(facts, raw.included_length, raw.original_length,
                              ts.utc_ns)
                record_source.append(sid)
                record_offset.append(raw.data_offset)
                max_drops = max(max_drops, raw.drops)
                processed += 1
                if processed % _PROGRESS_EVERY == 0:
                    if progress is not None:
                        progress("index", processed, total_estimate)
                    check_cancel()
            except OperationCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad record shouldn't kill folder
                record_errors += 1
                if record_errors <= 10:
                    notes.append("record read error in %s: %s" % (
                        os.path.basename(source.original), exc))
                continue

        index = builder.build()
        self._builder = None
        self._record_source = record_source
        self._record_offset = record_offset
        self._capture = None
        capture_notes = list(notes)
        capture_notes.append("index: %s" % (
            "disk-backed mmap" if use_disk else "in-memory"))
        if multi:
            names = [os.path.basename(s.original) for s in self._sources]
            shown = ", ".join(names[:12])
            if len(names) > 12:
                shown += ", ... (+%d)" % (len(names) - 12)
            capture_notes.insert(0, "merged %d files: %s" % (len(names), shown))
            if skipped:
                capture_notes.append("skipped %d file(s)" % skipped)
            if duplicates:
                capture_notes.append("deduplicated %d overlapping record(s)"
                                     % duplicates)
        if type_fallbacks:
            capture_notes.append("%d record(s) missing H4 type byte; inferred"
                                 % type_fallbacks)
        if resolver.inferred_count:
            capture_notes.append(
                "%d connection epoch(s) inferred from ACL traffic "
                "(no Connection Complete in capture)" % resolver.inferred_count)
        if mixed_time_bases:
            capture_notes.append("mixed timestamp conventions detected")
        elif first_time_base is TimeBase.YEAR_ZERO:
            capture_notes.append("timestamps: year-0 based (Android btsnoop)")
        elif first_time_base is TimeBase.UNIX_EPOCH:
            capture_notes.append("timestamps: Unix epoch based")

        headers = {s.header.datalink for s in self._sources}
        first_header = self._sources[0].header
        if len(headers) > 1:
            capture_notes.append("mixed datalink types: %s"
                                 % ", ".join(str(h) for h in sorted(headers)))
        fingerprint = hashlib.sha1(
            "|".join("%s:%d" % (os.path.basename(s.original), s.size)
                     for s in self._sources).encode("utf-8")).hexdigest()[:16]
        capture = Capture(
            id=CaptureId(
                path=root,
                size=total_size,
                mtime_ns=max(s.mtime_ns for s in self._sources),
                header_fingerprint=fingerprint,
            ),
            header=CaptureHeader(
                version=first_header.version,
                datalink=first_header.datalink,
                magic_ok=True,
            ),
            index=index,
            statistics=stats.build(
                skipped_records=record_errors,
                out_of_order=builder.out_of_order,
                total_drops=max_drops,
                connection_count=len(resolver.epochs),
            ),
            connections=tuple(resolver.epochs),
            notes=tuple(capture_notes),
        )
        self._capture = capture
        if progress is not None:
            progress("index", index.record_count, index.record_count)
        return capture

    def _push_next(self, sid: int, heap: List[tuple]) -> None:
        source = self._sources[sid]
        try:
            raw = next(source.records)
        except StopIteration:
            return
        ts = normalize_timestamp(raw.ts_us, source.mtime_ns)
        heapq.heappush(heap, (ts.utc_ns, sid, raw.index, raw, ts))


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _file_signature(path: str) -> tuple:
    """Full-file SHA-256 (streamed).  Used only to skip identical copies."""
    size = os.path.getsize(path)
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
    return size, digest.hexdigest()


def _is_candidate(path: str) -> bool:
    """Cheap content/name check for an HCI log file."""
    try:
        size = os.path.getsize(path)
        if size < 9:
            return False
        with open(path, "rb") as handle:
            head = handle.read(16)
            if head[:8] == MAGIC:
                return True
            if len(head) >= 10 and looks_like_btsnooz(head):
                # Verify the zlib stream just enough to avoid random binaries.
                handle.seek(9)
                probe = handle.read(2)
                if len(probe) == 2 and probe[0] == 0x78:
                    return True
            name = os.path.basename(path).lower()
            hinted = any(hint in name for hint in _CANDIDATE_NAME_HINTS)
            handle.seek(0)
            chunk = handle.read(min(size, 262144))
            if b"BTSNOOP_LOG_SUMMARY" in chunk:
                return True
            if not hinted:
                return False
            # Bare base64 btsnooz (uuencoded bugreport summary).
            sample = chunk.strip()
            if sample and all(chr(b).isalnum() or chr(b) in "+/=\r\n"
                              for b in sample[:256]):
                return True
            return False
    except OSError:
        return False


def scan_path(path: str, count: bool = False) -> dict:
    """Quick inventory of capture files under a file/folder/zip/gz path."""
    repo = FolderCaptureRepository()
    root = os.path.abspath(path)
    if not os.path.exists(root):
        raise CaptureOpenError("path does not exist: %s" % root)
    try:
        files, notes, total_size = repo._discover(root)
        if not files:
            raise UnsupportedFormatError(
                "no btsnoop/btsnooz logs found under %s" % root)
        entries = []
        for item in files:
            in_temp = any(item.startswith(d) for d in repo._temp_dirs)
            entry = {
                "name": os.path.basename(item),
                "path": None if in_temp else item,
                "container": root if in_temp else None,
                "member": os.path.basename(item) if in_temp else None,
                "bytes": os.path.getsize(item),
            }
            try:
                actual, snooz_note, temp = prepare_capture(item)
                if temp:
                    repo._temp_files.append(temp)
                reader = BtsnoopReader(actual)
                header = reader.open()
                entry["kind"] = "btsnoop"
                entry["version"] = header.version
                entry["datalink"] = header.datalink
                if snooz_note:
                    entry["note"] = snooz_note
                if count:
                    n = 0
                    for _ in reader.iter_records():
                        n += 1
                    entry["records"] = n
                reader.close()
            except Exception as exc:  # noqa: BLE001
                entry["kind"] = "unknown"
                entry["error"] = str(exc)
            entries.append(entry)
        return {
            "path": root,
            "files": entries,
            "file_count": len(entries),
            "total_bytes": total_size,
            "notes": notes,
        }
    finally:
        repo.close()
