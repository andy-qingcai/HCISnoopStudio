"""Derive handle <-> address connection epochs from HCI events.

Only events that actually establish/tear down a connection are considered:
BR/EDR Connection Complete/Disconnection Complete, LE Connection Complete
(including enhanced variants) and LE Disconnection Complete.  A handle can be
reused after disconnect, so a new Connection Complete for an active handle
closes the previous epoch at index-1 before opening a new one.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from ..model.connection import ConnectionEpoch
from ..model.enums import PacketType
from ..model.values import BtAddress, Handle

_EVENT_CONNECTION_COMPLETE = 0x03
_EVENT_DISCONNECTION_COMPLETE = 0x05
_EVENT_LE_META = 0x3E

_LE_CONNECTION_COMPLETE = {0x01, 0x0A, 0x29}
_LE_ENHANCED = {0x0A, 0x29}


class ConnectionResolver:
    def __init__(self) -> None:
        self._epochs: List[ConnectionEpoch] = []
        self._active: Dict[int, int] = {}  # handle -> epoch id
        self._last_index = -1

    @property
    def epochs(self) -> List[ConnectionEpoch]:
        return list(self._epochs)

    def observe(self, index: int, packet_type: int, payload: bytes):
        """Update epochs from one record and return the epoch for this record.

        Normally the repository asks ``epoch_for_handle``; connection and
        disconnection events need an explicit result because they start/end
        the epoch at this very record.
        """
        self._last_index = index
        if packet_type != PacketType.EVENT or len(payload) < 2:
            return None
        code = payload[0]
        plen = payload[1]
        params = payload[2:2 + plen]
        if code == _EVENT_CONNECTION_COMPLETE and len(params) >= 11:
            status = params[0]
            if status != 0:
                return
            handle = params[1] | (params[2] << 8)
            address = BtAddress.from_hci(params[3:9])
            return self._start(index, handle, address, "unknown", "Connection Complete")
        elif code == _EVENT_DISCONNECTION_COMPLETE and len(params) >= 3:
            status = params[0]
            handle = params[1] | (params[2] << 8)
            if status == 0:
                epoch_id = self._active.get(handle)
                self._close(index, handle)
                return epoch_id
        elif code == _EVENT_LE_META and params:
            sub = params[0]
            body = params[1:]
            if sub in _LE_CONNECTION_COMPLETE and len(body) >= 11:
                status = body[0]
                if status != 0:
                    return
                handle = body[1] | (body[2] << 8)
                role = {0: "central", 1: "peripheral"}.get(body[3], "unknown")
                address = BtAddress.from_hci(body[5:11])
                evidence = "LE Enhanced Connection Complete" if sub in _LE_ENHANCED else "LE Connection Complete"
                return self._start(index, handle, address, role, evidence)
        return None

    def epoch_for_handle(self, handle: int) -> int:
        if handle is None or handle < 0:
            return -1
        return self._active.get(handle, -1)

    def ensure_epoch(self, index: int, handle: int) -> int:
        """Return an active epoch, or infer one when a capture starts mid-link."""
        if not 0 <= handle <= 0x0FFF:
            return -1
        existing = self._active.get(handle)
        if existing is not None:
            return existing
        epoch = ConnectionEpoch(
            epoch_id=len(self._epochs),
            handle=Handle(handle),
            address=None,
            start_index=index,
            role="unknown",
            evidence="inferred (no Connection Complete)",
        )
        self._epochs.append(epoch)
        self._active[handle] = epoch.epoch_id
        return epoch.epoch_id

    @property
    def inferred_count(self) -> int:
        return sum(1 for e in self._epochs if e.evidence.startswith("inferred"))

    def _start(self, index: int, handle: int, address: Optional[BtAddress],
               role: str, evidence: str) -> Optional[int]:
        if not 0 <= handle <= 0x0FFF:
            return None
        previous = self._active.get(handle)
        if previous is not None:
            self._close_at(previous, max(0, index - 1))
        epoch = ConnectionEpoch(
            epoch_id=len(self._epochs),
            handle=Handle(handle),
            address=address,
            start_index=index,
            end_index=-1,
            role=role,
            evidence=evidence,
        )
        self._epochs.append(epoch)
        self._active[handle] = epoch.epoch_id
        return epoch.epoch_id

    def _close(self, index: int, handle: int) -> None:
        epoch_id = self._active.get(handle)
        if epoch_id is not None:
            self._close_at(epoch_id, index)
            self._active.pop(handle, None)

    def _close_at(self, epoch_id: int, index: int) -> None:
        epoch = self._epochs[epoch_id]
        if epoch.end_index < 0:
            self._epochs[epoch_id] = epoch.with_end(max(epoch.start_index, index))
