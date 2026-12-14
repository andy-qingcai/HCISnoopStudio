"""Connection epochs: time-scoped handle <-> address bindings.

A controller may reuse an HCI connection handle after a disconnect, so the
handle alone is not a stable connection identity.  The resolver emits one
epoch per (handle, connection) and the index stores an ``epoch_id`` per
record, enabling correct address filtering and display.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .enums import Direction  # noqa: F401  (documented relationship)
from .values import BtAddress, Handle


@dataclass(frozen=True)
class ConnectionEpoch:
    """One handle/address binding over a half-open record interval."""

    epoch_id: int
    handle: Handle
    address: Optional[BtAddress]
    start_index: int
    end_index: int = -1  # -1 = still open at end of capture
    role: str = "unknown"
    evidence: str = ""

    @property
    def is_open(self) -> bool:
        return self.end_index < 0

    def contains_record(self, index: int) -> bool:
        if index < self.start_index:
            return False
        return self.is_open or index <= self.end_index

    @property
    def address_label(self) -> str:
        return str(self.address) if self.address is not None else "unknown"

    def with_end(self, index: int) -> "ConnectionEpoch":
        return ConnectionEpoch(
            epoch_id=self.epoch_id,
            handle=self.handle,
            address=self.address,
            start_index=self.start_index,
            end_index=index,
            role=self.role,
            evidence=self.evidence,
        )

    def __str__(self) -> str:
        return "%s %s #%d..#%d (%s)" % (
            self.handle,
            self.address_label,
            self.start_index,
            self.end_index,
            self.role,
        )
