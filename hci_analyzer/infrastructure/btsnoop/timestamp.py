"""btsnoop timestamp normalization.

Facts (verified against Wireshark wiretap/btsnoop.c and AOSP):

* The record timestamp is a big-endian uint64 in microseconds.
* Symbian's btsnoop (and Android, which follows it) counts microseconds from
  year 0.  Android adds the constant 0x00DCDDB30F2F8000 when writing, and
  Wireshark subtracts exactly that constant when reading.
* Some third-party tools write plain Unix-epoch microseconds instead.  The
  two ranges are far apart for any plausible capture (Unix 2026 ~1.77e15,
  year-0 2026 ~6.39e16), so a threshold works without guessing.
"""
from __future__ import annotations

from ...domain.model.enums import TimeBase
from ...domain.model.values import Timestamp

# Microseconds between the btsnoop year-0 epoch and the Unix epoch, as used
# by Android and Wireshark.  Note: this is 12 days away from a naive
# proleptic-Gregorian computation (719528 days), but interoperability with
# Android/Wireshark is what matters for display.
BTSNOOP_EPOCH_US = 0x00DCDDB30F2F8000

# Plausibility window for a captured log (2000-01-01 .. 2100-01-01), ns.
_MIN_PLAUSIBLE_NS = 946684800 * 1_000_000_000
_MAX_PLAUSIBLE_NS = 4102444800 * 1_000_000_000


def normalize_timestamp(raw_us: int, file_mtime_ns: int = 0) -> Timestamp:
    """Convert a raw btsnoop timestamp to UTC nanoseconds.

    ``file_mtime_ns`` is accepted for future heuristics/debugging; the current
    separation between the two conventions is unambiguous, so it is not used
    for the decision (kept in the signature to document intent).
    """
    if raw_us <= 0:
        return Timestamp(raw_us=raw_us, utc_ns=0, time_base=TimeBase.UNIX_EPOCH,
                         inferred=True)

    if raw_us >= BTSNOOP_EPOCH_US:
        unix_ns = (raw_us - BTSNOOP_EPOCH_US) * 1000
        base = TimeBase.YEAR_ZERO
    else:
        unix_ns = raw_us * 1000
        base = TimeBase.UNIX_EPOCH

    # Corrupt files can carry timestamps beyond datetime/uint64 range.
    if not (0 <= unix_ns <= 0x7FFFFFFFFFFFFFFF):
        return Timestamp(raw_us=raw_us, utc_ns=0, time_base=TimeBase.UNKNOWN,
                         inferred=True)
    inferred = not (_MIN_PLAUSIBLE_NS <= unix_ns <= _MAX_PLAUSIBLE_NS)
    return Timestamp(raw_us=raw_us, utc_ns=unix_ns, time_base=base,
                     inferred=inferred)


def detect_time_base(raw_us: int) -> TimeBase:
    """Convenience for tests/tools: which convention does this raw value use?"""
    if raw_us <= 0:
        return TimeBase.UNKNOWN
    return TimeBase.YEAR_ZERO if raw_us >= BTSNOOP_EPOCH_US else TimeBase.UNIX_EPOCH
