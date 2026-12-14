"""Compact append-only string pool used for record summaries.

A Python ``list[str]`` of 1M summaries costs ~100 MB in object overhead; the
pool stores the UTF-8 bytes back to back plus a uint64 offset per record
(~50 MB + 8 MB for typical summaries).
"""
from __future__ import annotations

from array import array
from typing import Tuple


class TextPool:
    __slots__ = ("_buf", "_offsets")

    def __init__(self) -> None:
        self._buf = bytearray()
        self._offsets = array("Q", [0])

    def __len__(self) -> int:
        return len(self._offsets) - 1

    def append(self, text: str) -> None:
        self._buf += text.encode("utf-8", "replace")
        self._offsets.append(len(self._buf))

    def get(self, index: int) -> str:
        start = self._offsets[index]
        end = self._offsets[index + 1]
        return self._buf[start:end].decode("utf-8", "replace")

    def freeze(self) -> Tuple[bytearray, array]:
        # Keep the bytearray to avoid a second ~N MB copy at peak; regex and
        # slicing work on bytearray just like bytes.
        return self._buf, self._offsets
