"""ACL/L2CAP reassembly helpers shared by detail and payload filters."""
from __future__ import annotations

from typing import Optional

from ..domain.model.packet import AclFragment
from ..domain.services.decoder import AclStreamReassembler, parse_acl_header
from .session import CaptureSession

MAX_FRAGMENT_WINDOW = 256


def reassemble_acl_at(session: CaptureSession, index: int):
    """Return a complete ReassembledPdu for the ACL PDU starting at/around index.

    * index on a first fragment: scan forward (same handle/direction).
    * index on a continuation: scan backward for the nearest first fragment.
    Returns None for non-ACL, reserved PB, missing start, or incomplete PDU.
    """
    capture = session.capture
    arrays = capture.index
    repository = session.repository
    payload = repository.read_payload(capture, index)
    fragment = parse_acl_header(payload)
    if fragment is None or fragment.pb == 0b11:
        return None
    handle = fragment.handle
    direction = arrays.flags[index] & 1
    start = index
    start_fragment = fragment

    if fragment.is_continuation:
        found = _find_start(session, index, handle, direction)
        if found is None:
            return None
        start, start_fragment = found

    reassembler = AclStreamReassembler()
    pdu = reassembler.feed(start, start_fragment, direction)
    if pdu is not None:
        return pdu

    end = min(capture.record_count, start + MAX_FRAGMENT_WINDOW)
    for j in range(start + 1, end):
        if arrays.handles[j] != handle:
            continue
        if (arrays.flags[j] & 1) != direction:
            continue
        other = parse_acl_header(repository.read_payload(capture, j))
        if other is None:
            continue
        if other.is_first:
            # A new PDU started before this one completed; give up.
            break
        pdu = reassembler.feed(j, other, direction)
        if pdu is not None:
            return pdu
    return None


def _find_start(session: CaptureSession, index: int, handle: int,
                direction: int) -> Optional[tuple]:
    capture = session.capture
    arrays = capture.index
    repository = session.repository
    lower = max(0, index - MAX_FRAGMENT_WINDOW)
    for j in range(index - 1, lower - 1, -1):
        if arrays.handles[j] != handle:
            continue
        if (arrays.flags[j] & 1) != direction:
            continue
        fragment = parse_acl_header(repository.read_payload(capture, j))
        if fragment is not None and fragment.handle == handle and fragment.is_first:
            return j, fragment
    return None
