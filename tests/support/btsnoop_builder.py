"""Synthetic btsnoop builder for tests and sample generation.

Produces byte-exact H4 (datalink 1002) captures without any external fixture.
"""
from __future__ import annotations

import struct
from typing import Optional, Sequence

from hci_analyzer.infrastructure.btsnoop.timestamp import BTSNOOP_EPOCH_US

MAGIC = b"btsnoop\x00"


def hci_address(text: str) -> bytes:
    raw = bytes.fromhex(text.replace(":", ""))
    return bytes(reversed(raw))


def year0_us(unix_seconds: float) -> int:
    return int(unix_seconds * 1_000_000) + BTSNOOP_EPOCH_US


class BtsnoopBuilder:
    def __init__(self, datalink: int = 1002, version: int = 1) -> None:
        self.datalink = datalink
        self.version = version
        self._records = bytearray()

    # -- generic -------------------------------------------------------
    def raw_record(
        self,
        ts_us: int,
        data: bytes,
        flags: int = 0,
        drops: int = 0,
        original_length: Optional[int] = None,
        included_length: Optional[int] = None,
    ) -> "BtsnoopBuilder":
        orig = len(data) if original_length is None else original_length
        incl = len(data) if included_length is None else included_length
        self._records += struct.pack(">IIIIQ", orig, incl, flags, drops, ts_us)
        self._records += data
        return self

    # -- HCI commands --------------------------------------------------
    def command(self, ts_us: int, opcode: int, params: bytes = b"") -> "BtsnoopBuilder":
        data = bytes([0x01]) + struct.pack("<H", opcode) + bytes([len(params)]) + params
        return self.raw_record(ts_us, data, flags=0x02)

    def command_complete(self, ts_us: int, opcode: int, status: int = 0,
                         returns: bytes = b"") -> "BtsnoopBuilder":
        params = bytes([1]) + struct.pack("<H", opcode) + bytes([status]) + returns
        return self.event(ts_us, 0x0E, params)

    def command_status(self, ts_us: int, opcode: int, status: int = 0) -> "BtsnoopBuilder":
        params = bytes([status, 1]) + struct.pack("<H", opcode)
        return self.event(ts_us, 0x0F, params)

    # -- HCI events ----------------------------------------------------
    def event(self, ts_us: int, code: int, params: bytes = b"",
              direction_rx: bool = True) -> "BtsnoopBuilder":
        data = bytes([0x04, code, len(params)]) + params
        flags = 0x03 if direction_rx else 0x02
        return self.raw_record(ts_us, data, flags=flags)

    def le_connection_complete(
        self, ts_us: int, handle: int, address: str, role: int = 1,
        status: int = 0, interval: int = 24,
    ) -> "BtsnoopBuilder":
        params = bytes([0x01, status])
        params += struct.pack("<H", handle)
        params += bytes([role, 0])  # role, peer address type (public)
        params += hci_address(address)
        params += struct.pack("<HHH", interval, 0, 500)
        params += bytes([0])
        return self.event(ts_us, 0x3E, params)

    def le_advertising_report(self, ts_us: int, address: str,
                              data: bytes = b"\x02\x01\x06",
                              rssi: int = -50) -> "BtsnoopBuilder":
        params = bytes([0x02, 1, 0x00, 0x00])
        params += hci_address(address)
        params += bytes([len(data)]) + data + bytes([rssi & 0xFF])
        return self.event(ts_us, 0x3E, params)

    def disconnection_complete(self, ts_us: int, handle: int,
                               reason: int = 0x13) -> "BtsnoopBuilder":
        params = bytes([0x00]) + struct.pack("<H", handle) + bytes([reason])
        return self.event(ts_us, 0x05, params)

    # -- ACL / L2CAP ---------------------------------------------------
    def acl(self, ts_us: int, handle: int, pb: int, data: bytes,
            direction_tx: bool = True, bc: int = 0) -> "BtsnoopBuilder":
        word = (handle & 0x0FFF) | ((pb & 0x03) << 12) | ((bc & 0x03) << 14)
        body = struct.pack("<HH", word, len(data)) + data
        data_bytes = bytes([0x02]) + body
        return self.raw_record(ts_us, data_bytes, flags=0x00 if direction_tx else 0x01)

    def acl_l2cap(
        self,
        ts_us: int,
        handle: int,
        cid: int,
        payload: bytes,
        direction_tx: bool = True,
        max_fragment: int = 27,
        ts_step: int = 0,
    ) -> "BtsnoopBuilder":
        pdu = struct.pack("<HH", len(payload), cid) + payload
        first = True
        offset = 0
        while pdu:
            chunk = pdu[:max_fragment]
            pdu = pdu[max_fragment:]
            pb = 0b10 if first else 0b01
            self.acl(ts_us + offset * ts_step, handle, pb, chunk,
                     direction_tx=direction_tx)
            first = False
            offset += 1
        return self

    def att(self, ts_us: int, handle: int, cid: int, opcode: int,
            payload: bytes = b"", direction_tx: bool = True,
            max_fragment: int = 27) -> "BtsnoopBuilder":
        return self.acl_l2cap(ts_us, handle, cid, bytes([opcode]) + payload,
                              direction_tx=direction_tx, max_fragment=max_fragment)

    def smp(self, ts_us: int, handle: int, opcode: int, payload: bytes = b"",
            direction_tx: bool = True) -> "BtsnoopBuilder":
        return self.acl_l2cap(ts_us, handle, 0x0006, bytes([opcode]) + payload,
                              direction_tx=direction_tx)

    def l2cap_signal(self, ts_us: int, handle: int, code: int, identifier: int,
                     payload: bytes = b"", direction_tx: bool = True) -> "BtsnoopBuilder":
        body = bytes([code, identifier]) + struct.pack("<H", len(payload)) + payload
        return self.acl_l2cap(ts_us, handle, 0x0001, body, direction_tx=direction_tx)

    # -- SCO / ISO -----------------------------------------------------
    def sco(self, ts_us: int, handle: int, payload: bytes = b"",
            direction_tx: bool = True) -> "BtsnoopBuilder":
        word = handle & 0x0FFF
        data = bytes([0x03]) + struct.pack("<HB", word, len(payload)) + payload
        return self.raw_record(ts_us, data, flags=0x00 if direction_tx else 0x01)

    def iso(self, ts_us: int, handle: int, payload: bytes = b"",
            seq: int = 0, direction_tx: bool = True, pb: int = 2,
            status: int = 0, timestamp: int = None) -> "BtsnoopBuilder":
        """HCI ISO data per Core 5.4: 4-byte header (+ timestamp) (+ seq/sdu len)."""
        ts_flag = 1 if timestamp is not None else 0
        word = (handle & 0x0FFF) | ((pb & 0x03) << 12) | ((ts_flag & 0x01) << 14)
        header = struct.pack("<HH", word, len(payload) & 0x3FFF)
        if ts_flag:
            header += struct.pack("<I", timestamp & 0xFFFFFFFF)
        if pb in (0, 2):
            header += struct.pack("<HH", seq & 0xFFFF,
                                  (len(payload) & 0x0FFF) | ((status & 0x03) << 14))
        data = bytes([0x05]) + header + payload
        return self.raw_record(ts_us, data, flags=0x00 if direction_tx else 0x01)

    # -- output --------------------------------------------------------
    def to_bytes(self) -> bytes:
        header = MAGIC + struct.pack(">II", self.version, self.datalink)
        return header + bytes(self._records)

    def write(self, path: str) -> str:
        with open(path, "wb") as handle:
            handle.write(self.to_bytes())
        return path
