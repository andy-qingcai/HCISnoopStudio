"""Time formatting for the UI/CSV (presentation-agnostic, stdlib datetime)."""
from __future__ import annotations

import datetime as _dt

UTC = _dt.timezone.utc


def _fallback(ns: int) -> str:
    return "invalid-ts(%d)" % ns


def format_utc(ns: int) -> str:
    sec, rem = divmod(ns, 1_000_000_000)
    try:
        dt = _dt.datetime.fromtimestamp(sec, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return _fallback(ns)
    return dt.strftime("%Y-%m-%d %H:%M:%S") + (".%03d" % (rem // 1_000_000))


def format_utc_iso(ns: int) -> str:
    sec, rem = divmod(ns, 1_000_000_000)
    try:
        dt = _dt.datetime.fromtimestamp(sec, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return _fallback(ns)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + (".%03dZ" % (rem // 1_000_000))


def format_local(ns: int) -> str:
    sec, rem = divmod(ns, 1_000_000_000)
    try:
        dt = _dt.datetime.fromtimestamp(sec).astimezone()
    except (OverflowError, OSError, ValueError):
        return _fallback(ns)
    return dt.strftime("%Y-%m-%d %H:%M:%S") + (".%03d" % (rem // 1_000_000))


def format_time(ns: int, style: str = "utc") -> str:
    if style == "local":
        return format_local(ns)
    if style == "iso":
        return format_utc_iso(ns)
    return format_utc(ns)


def format_relative(ns: int, base_ns: int) -> str:
    return "%.3f" % ((ns - base_ns) / 1_000_000.0)


def format_duration_ms(ms: float) -> str:
    if ms < 1000:
        return "%.0f ms" % ms
    return "%.2f s" % (ms / 1000.0)


def format_span(ns: int) -> str:
    """Human-readable duration for headers/summaries."""
    seconds = ns / 1_000_000_000.0
    if seconds < 1:
        return "%.1f ms" % (seconds * 1000.0)
    if seconds < 60:
        return "%.2f s" % seconds
    if seconds < 3600:
        return "%d min %.1f s" % (seconds // 60, seconds % 60)
    if seconds < 86400:
        return "%d h %d min" % (seconds // 3600, (seconds % 3600) // 60)
    return "%d d %d h" % (seconds // 86400, (seconds % 86400) // 3600)
