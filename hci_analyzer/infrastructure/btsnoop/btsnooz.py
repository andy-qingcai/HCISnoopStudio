"""Android btsnooz decoding (bugreport HCI log summary).

Format (verified against AOSP system/tools/scripts/btsnooz.py):

    9-byte uncompressed header: int8 version (1|2), uint64 last_timestamp
    zlib-compressed stream of records:
        v1: uint16 length, uint32 delta, int8 type, length-1 bytes data
        v2: uint16 length, uint16 packet_length, uint32 delta, int8 type,
            length-1 bytes data

``length`` includes the one-byte HCI packet type indicator.  Deltas are
subtracted from the last timestamp to recover the first one, then added
back while writing.  Output is a standard btsnoop H4 file (datalink 1002).

Note: the AOSP script names the fields ``*_ms`` but adds them directly to a
microsecond epoch constant; modern Android stores microseconds.  We follow
AOSP for compatibility.  See docs/02-research/btsnoop-format.md.
"""
from __future__ import annotations

import base64
import binascii
import os
import struct
import tempfile
import zlib
from typing import Optional, Tuple

from .timestamp import BTSNOOP_EPOCH_US

MAGIC = b"btsnoop\x00"
H4_DATALINK = 1002

TYPE_IN_EVT = 0x10
TYPE_IN_ACL = 0x11
TYPE_IN_SCO = 0x12
TYPE_IN_ISO = 0x17
TYPE_OUT_CMD = 0x20
TYPE_OUT_ACL = 0x21
TYPE_OUT_SCO = 0x22
TYPE_OUT_ISO = 0x2D

_TYPE_TO_HCI = {
    TYPE_IN_EVT: 0x04,
    TYPE_IN_ACL: 0x02,
    TYPE_IN_SCO: 0x03,
    TYPE_IN_ISO: 0x05,
    TYPE_OUT_CMD: 0x01,
    TYPE_OUT_ACL: 0x02,
    TYPE_OUT_SCO: 0x03,
    TYPE_OUT_ISO: 0x05,
}

_IN_TYPES = {TYPE_IN_EVT, TYPE_IN_ACL, TYPE_IN_SCO, TYPE_IN_ISO}


def looks_like_btsnooz(data: bytes) -> bool:
    if len(data) < 10:
        return False
    if data[:8] == MAGIC:
        return False
    # Version 1/2 plus a zlib stream; the CMF byte is usually 0x78 but we do
    # not require it (decode_btsnooz validates the stream).
    return data[0] in (1, 2)


def decode_btsnooz(data: bytes) -> bytes:
    """Decode a raw (not base64) btsnooz blob into btsnoop bytes."""
    if len(data) < 10:
        raise ValueError("btsnooz data is too short")
    version, last_timestamp = struct.unpack_from("<bQ", data, 0)
    if version not in (1, 2):
        raise ValueError("unsupported btsnooz version %r" % version)
    try:
        payload = zlib.decompress(data[9:])
    except zlib.error as exc:
        raise ValueError("btsnooz zlib stream is corrupt: %s" % exc)

    records = _scan_records(version, payload)
    first_ts = (last_timestamp + BTSNOOP_EPOCH_US) & 0xFFFFFFFFFFFFFFFF
    for _length, _orig, delta, _type, _offset, _data_len in records:
        first_ts = (first_ts - delta) & 0xFFFFFFFFFFFFFFFF

    out = bytearray(MAGIC + struct.pack(">II", 1, H4_DATALINK))
    ts = first_ts
    for length, orig, delta, snooz_type, offset, data_len in records:
        ts = (ts + delta) & 0xFFFFFFFFFFFFFFFF
        hci_type = _TYPE_TO_HCI.get(snooz_type)
        if hci_type is None:
            continue
        flags = 0x01 if snooz_type in _IN_TYPES else 0x00
        out += struct.pack(">IIIIQ", orig, length, flags, 0, ts)
        out.append(hci_type)
        start = offset
        out += payload[start:start + data_len]
    return bytes(out)


def _scan_records(version: int, payload: bytes):
    records = []
    offset = 0
    size = len(payload)
    while offset < size:
        if version == 1:
            if offset + 7 > size:
                break
            length, delta, snooz_type = struct.unpack_from("<HIb", payload, offset)
            header_size = 7
        else:
            if offset + 9 > size:
                break
            length, packet_length, delta, snooz_type = struct.unpack_from(
                "<HHIb", payload, offset)
            header_size = 9
        data_len = length - 1
        if data_len < 0 or offset + header_size + data_len > size:
            break
        orig = length if version == 1 else packet_length
        records.append((length, orig, delta, snooz_type,
                        offset + header_size, data_len))
        offset += header_size + data_len
    return records


# ---------------------------------------------------------------------------
# file / bugreport handling
# ---------------------------------------------------------------------------
def decode_btsnooz_file(path: str) -> Optional[bytes]:
    """Try to decode ``path`` as raw btsnooz, base64, or a bugreport snippet."""
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    if data[:8] == MAGIC:
        return None
    if looks_like_btsnooz(data):
        try:
            return decode_btsnooz(data)
        except ValueError:
            return None

    # Bugreport text: only decode the BTSNOOP_LOG_SUMMARY section.
    try:
        text = data.decode("utf-8", "ignore")
    except Exception:
        return None
    blob = _extract_bugreport_blob(text)
    if blob is not None:
        try:
            return decode_btsnooz(blob)
        except ValueError:
            return None
    return None


def _extract_bugreport_blob(text: str) -> Optional[bytes]:
    begin = "--- BEGIN:BTSNOOP_LOG_SUMMARY"
    end = "--- END:BTSNOOP_LOG_SUMMARY"
    if begin in text:
        start = text.index(begin)
        start = text.find("\n", start)
        stop = text.find(end, start + 1)
        if start < 0 or stop < 0:
            return None
        lines = []
        for line in text[start:stop].splitlines():
            line = line.strip()
            if not line or line.startswith("---"):
                continue
            lines.append(line)
        try:
            return base64.b64decode("".join(lines), validate=False)
        except (binascii.Error, ValueError):
            return None
    # Bare base64 file (uuencoded btsnooz) - only if the alphabet is plausible.
    compact = "".join(text.split())
    if len(compact) < 16:
        return None
    if not all(ch.isalnum() or ch in "+/=" for ch in compact):
        return None
    try:
        return base64.b64decode(compact, validate=False)
    except (binascii.Error, ValueError):
        return None


def prepare_capture(path: str) -> Tuple[str, Optional[str], Optional[str]]:
    """Return (actual_path, note, temp_path_to_clean).

    If ``path`` is a btsnooz blob/bugreport, decode it to a temporary btsnoop
    file and return that path; otherwise return the original path unchanged.
    """
    with open(path, "rb") as handle:
        head = handle.read(9)
    if head[:8] == MAGIC:
        return path, None, None
    decoded = decode_btsnooz_file(path)
    if decoded is None:
        return path, None, None
    fd, temp_path = tempfile.mkstemp(prefix="hci_snooz_", suffix=".btsnoop")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(decoded)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise
    return temp_path, "decoded btsnooz from %s" % os.path.basename(path), temp_path
