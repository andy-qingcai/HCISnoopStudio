"""Memory-mapped btsnoop file reader.

Layout (all integers big-endian):

    file header (16 bytes)
        magic[8] = b"btsnoop\\0"
        uint32 version (1)
        uint32 datalink (1001 H1 / 1002 H4 are supported)

    record header (24 bytes)
        uint32 original_length
        uint32 included_length
        uint32 flags          bit0 direction, bit1 command-or-event
        uint32 cumulative_drops
        uint64 timestamp_us   (year-0 based for Android, see timestamp.py)
        uint8  data[included_length]

For datalink 1002 (H4) the first data byte is the HCI packet type indicator
(0x01 command, 0x02 ACL, 0x03 SCO, 0x04 event, 0x05 ISO).  Datalink 1001 (H1)
has no indicator; the packet type is inferred from the flags.
"""
from __future__ import annotations

import hashlib
import mmap
import os
import struct
from typing import Iterator, NamedTuple, Optional

from ...domain.errors import CaptureOpenError, UnsupportedFormatError
from ...domain.model.enums import DatalinkType, PacketType
from ...domain.model.values import CaptureHeader

MAGIC = b"btsnoop\x00"
FILE_HEADER_SIZE = 16
RECORD_HEADER_SIZE = 24
_SUPPORTED_DATALINKS = (DatalinkType.HCI_H1, DatalinkType.HCI_H4)

_FILE_HEADER = struct.Struct(">8sII")
_RECORD_HEADER = struct.Struct(">IIIIQ")
MAX_RECORD_SIZE = 1 << 20  # 1 MiB: far above any real HCI packet


class RawRecord(NamedTuple):
    """A record header plus the file offset of its data (cheap to create)."""

    index: int
    data_offset: int
    original_length: int
    included_length: int
    flags: int
    drops: int
    ts_us: int
    packet_type: int


class BtsnoopReader:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self._file = None
        self._mm = None
        self.header: Optional[CaptureHeader] = None
        self.notes = []
        self.skipped_records = 0
        self.truncated = False
        self.concatenated_headers = 0

    # -- lifecycle -----------------------------------------------------
    def open(self) -> CaptureHeader:
        try:
            self._file = open(self.path, "rb")
        except OSError as exc:
            raise CaptureOpenError("cannot open %s: %s" % (self.path, exc))
        try:
            size = os.fstat(self._file.fileno()).st_size
            if size < FILE_HEADER_SIZE:
                raise UnsupportedFormatError(
                    "file is too small to be a btsnoop capture (%d bytes)" % size
                )
            self._mm = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
            magic, version, datalink = _FILE_HEADER.unpack_from(self._mm, 0)
            if magic != MAGIC:
                raise UnsupportedFormatError(
                    "not a btsnoop capture (bad magic %r); pcap/H4/text logs are "
                    "not supported by this reader" % magic
                )
            if version != 1:
                self.notes.append("unexpected btsnoop version %d (expected 1)" % version)
            if datalink not in _SUPPORTED_DATALINKS:
                raise UnsupportedFormatError(
                    "unsupported btsnoop datalink %d (%s); supported: 1001 (H1), "
                    "1002 (H4/Android)"
                    % (datalink, _datalink_label(datalink))
                )
            self.header = CaptureHeader(version=version, datalink=datalink, magic_ok=True)
            return self.header
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self._mm is not None:
            try:
                self._mm.close()
            except Exception:
                pass
            self._mm = None
        if self._file is not None:
            try:
                self._file.close()
            except Exception:
                pass
            self._file = None

    def __enter__(self) -> "BtsnoopReader":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # -- data ----------------------------------------------------------
    @property
    def size(self) -> int:
        if self._mm is None:
            return 0
        return len(self._mm)

    def fingerprint(self) -> str:
        if self._mm is None or self._mm.size() < FILE_HEADER_SIZE:
            return ""
        return hashlib.sha1(self._mm[:FILE_HEADER_SIZE]).hexdigest()[:16]

    def iter_records(self) -> Iterator[RawRecord]:
        """Yield records until EOF or the first truncated record."""
        if self._mm is None:
            raise RuntimeError("reader is not open")
        offset = FILE_HEADER_SIZE
        end = len(self._mm)
        index = 0
        mm = self._mm
        while offset + RECORD_HEADER_SIZE <= end:
            # Naive concatenation (cat old.log new.log) leaves a second
            # 16-byte file header mid-stream.  Resync instead of treating it
            # as a gigantic record.
            if offset + 16 <= end and mm[offset:offset + 8] == MAGIC:
                version, datalink = struct.unpack_from(">II", mm, offset + 8)
                self.concatenated_headers += 1
                self.notes.append(
                    "concatenated capture header at offset %d (version %d, "
                    "datalink %d)" % (offset, version, datalink))
                offset += FILE_HEADER_SIZE
                continue
            orig_len, incl_len, flags, drops, ts_us = _RECORD_HEADER.unpack_from(mm, offset)
            data_offset = offset + RECORD_HEADER_SIZE
            if incl_len > MAX_RECORD_SIZE or incl_len > end - data_offset:
                self.truncated = True
                self.skipped_records += 1
                break
            if incl_len == 0:
                self.skipped_records += 1
                offset = data_offset
                continue
            packet_type = mm[data_offset]
            yield RawRecord(
                index=index,
                data_offset=data_offset,
                original_length=orig_len,
                included_length=incl_len,
                flags=flags,
                drops=drops,
                ts_us=ts_us,
                packet_type=packet_type,
            )
            index += 1
            offset = data_offset + incl_len

        if offset < end and not self.truncated:
            # leftover bytes smaller than a record header
            self.truncated = True
            self.skipped_records += 1

    def estimate_records(self) -> int:
        """Count records by walking only the 24-byte headers (fast ETA/percent)."""
        if self._mm is None:
            return 0
        offset = FILE_HEADER_SIZE
        end = len(self._mm)
        count = 0
        while offset + RECORD_HEADER_SIZE <= end:
            if offset + 16 <= end and self._mm[offset:offset + 8] == MAGIC:
                offset += FILE_HEADER_SIZE
                continue
            _orig, incl, _flags, _drops, _ts = _RECORD_HEADER.unpack_from(
                self._mm, offset)
            data_offset = offset + RECORD_HEADER_SIZE
            if incl > MAX_RECORD_SIZE or incl > end - data_offset:
                break
            if incl:
                count += 1
            offset = data_offset + incl
        return count

    def read_bytes(self, record: RawRecord, include_type_byte: bool = True) -> bytes:
        if self._mm is None:
            raise RuntimeError("reader is not open")
        start = record.data_offset
        length = record.included_length
        if not include_type_byte and self.header is not None:
            if self.header.datalink == DatalinkType.HCI_H4 and length > 0:
                start += 1
                length -= 1
        return self._mm[start:start + length]

    def read_indexed_bytes(self, data_offset: int, length: int) -> bytes:
        if self._mm is None:
            raise RuntimeError("reader is not open")
        return self._mm[data_offset:data_offset + length]


def infer_packet_type(datalink: int, record: RawRecord) -> int:
    """Resolve the HCI packet type for a record.

    H4 stores it as the first byte; H1 has no byte and Wireshark infers
    command/event from the flags, treating everything else as ACL.
    """
    if datalink == DatalinkType.HCI_H4:
        return record.packet_type
    if record.flags & 0x02:
        return int(PacketType.COMMAND) if not (record.flags & 0x01) else int(PacketType.EVENT)
    return int(PacketType.ACL)


def _datalink_label(datalink: int) -> str:
    try:
        return DatalinkType(datalink).label
    except ValueError:
        return "unknown"
