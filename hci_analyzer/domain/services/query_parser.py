"""Parse the search-box mini-language into a LogQuery.

Grammar (whitespace separated, all conditions ANDed):

    term              bare text, case-insensitive substring; multiple terms AND
    "a phrase"        quoted phrase (kept as one term)
    cat:att,smp       category OR-list
    dir:tx|rx         direction
    handle:0x40       exact handle
    epoch:12          connection epoch id
    addr:AA:BB:...    address or prefix (1..12 hex digits)
    opcode:0x2006     HCI command opcode (implies category COMMAND)
    event:0x3e        HCI event code
    att:0x1b          ATT opcode
    att_handle:0x1b   ATT attribute handle (exact or 0x10-0x1f range)
    uuid:2a4d         GATT UUID (16/32/128-bit exact, or /regex/)
    value:/pattern/   regex over ATT value (hex lower/upper/spaced + ASCII)
    regex:/pattern/   regex over summary + raw payload hex/ASCII
    sub:0x02          generic subtype code
    cid:0x0004        L2CAP CID
    status:0          status == 0
    status!=0         status != 0
    t:1.2-3.4         relative seconds since first record
    t@1700000000-...  absolute Unix seconds
    since:+1.5s       start bound: relative (+1.5s / 1500ms / 2m) or
    until:2026-12-15T10:00:00   absolute (ISO local/offset, @unix seconds)
    len:>=64          length comparison / range (len:64-128)
    truncated:true    only records with included_length < original_length
    deep              enable deep (raw payload hex) search

Unknown ``key:value`` raises QuerySyntaxError, except tokens that look like
Bluetooth addresses (``AA:BB:CC``) which become address filters.
"""
from __future__ import annotations

import datetime as _dt
import difflib
from decimal import Decimal, InvalidOperation
import re
from typing import List, Optional, Tuple

from ..errors import QuerySyntaxError
from ..model.enums import Direction, PacketCategory, QueryStatusOp
from ..model.gatt import GattUuidFilter, RegexFilter
from ..model.query import AddressFilter, LogQuery, StatusPredicate
from ..model.values import TimeRange

_ADDRESS_RE = re.compile(r"^(?:[0-9A-Fa-f]{2}:){1,5}[0-9A-Fa-f]{0,2}$")

_CATEGORY_ALIASES = {
    "command": (PacketCategory.COMMAND,),
    "cmd": (PacketCategory.COMMAND,),
    "event": (PacketCategory.EVENT,),
    "evt": (PacketCategory.EVENT,),
    "att": (PacketCategory.ACL_ATT,),
    "gatt": (PacketCategory.ACL_ATT,),
    "smp": (PacketCategory.ACL_SMP,),
    "l2cap": (PacketCategory.ACL_L2CAP_SIGNALING,),
    "signaling": (PacketCategory.ACL_L2CAP_SIGNALING,),
    "sig": (PacketCategory.ACL_L2CAP_SIGNALING,),
    "rfcomm": (PacketCategory.ACL_RFCOMM,),
    "sdp": (PacketCategory.ACL_SDP,),
    "other": (PacketCategory.ACL_OTHER,),
    "sco": (PacketCategory.SCO,),
    "iso": (PacketCategory.ISO,),
    "vendor": (PacketCategory.VENDOR,),
    "unknown": (PacketCategory.UNKNOWN,),
    "acl": (
        PacketCategory.ACL_ATT,
        PacketCategory.ACL_SMP,
        PacketCategory.ACL_L2CAP_SIGNALING,
        PacketCategory.ACL_RFCOMM,
        PacketCategory.ACL_SDP,
        PacketCategory.ACL_OTHER,
    ),
}

_DIRECTION_ALIASES = {
    "tx": Direction.HOST_TO_CONTROLLER,
    "sent": Direction.HOST_TO_CONTROLLER,
    "host": Direction.HOST_TO_CONTROLLER,
    "h2c": Direction.HOST_TO_CONTROLLER,
    "rx": Direction.CONTROLLER_TO_HOST,
    "recv": Direction.CONTROLLER_TO_HOST,
    "received": Direction.CONTROLLER_TO_HOST,
    "controller": Direction.CONTROLLER_TO_HOST,
    "c2h": Direction.CONTROLLER_TO_HOST,
}

_KNOWN_KEYS = {
    "cat",
    "category",
    "dir",
    "direction",
    "handle",
    "epoch",
    "addr",
    "address",
    "opcode",
    "event",
    "att",
    "att_opcode",
    "ao",
    "att_handle",
    "ah",
    "uuid",
    "value",
    "data",
    "regex",
    "packet",
    "packet_regex",
    "sub",
    "subtype",
    "cid",
    "status",
    "t",
    "time",
    "since",
    "from",
    "after",
    "until",
    "to",
    "before",
    "len",
    "length",
    "truncated",
    "trunc",
    "deep",
}


def _tokenize(text: str) -> List[str]:
    tokens: List[str] = []
    current: List[str] = []
    quote: Optional[str] = None
    escaped = False
    for ch in text:
        if escaped:
            if ch.isspace() or ch in ('"', "'", "\\"):
                current.append(ch)
            else:
                # Preserve regex escapes such as \d, \w, \.
                current.append("\\")
                current.append(ch)
            escaped = False
        elif quote is not None:
            if ch == quote:
                quote = None
            else:
                current.append(ch)
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "\\":
            escaped = True
        elif ch.isspace():
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(ch)
    if quote is not None:
        raise QuerySyntaxError("unterminated quoted string", text)
    if escaped:
        current.append("\\")
    if current:
        tokens.append("".join(current))
    return tokens


def _parse_int(value: str, token: str) -> int:
    value = value.strip()
    try:
        if value.lower().startswith("0x"):
            return int(value, 16)
        return int(value, 10)
    except ValueError:
        raise QuerySyntaxError("expected a number, got %r" % value, token)


def _parse_categories(value: str, token: str):
    result = set()
    for part in value.split(","):
        key = part.strip().lower()
        if not key:
            continue
        if key in _CATEGORY_ALIASES:
            result.update(_CATEGORY_ALIASES[key])
            continue
        # accept enum names such as ACL_ATT
        try:
            result.add(PacketCategory[key.upper()])
        except KeyError:
            raise QuerySyntaxError("unknown category %r" % part, token)
    if not result:
        raise QuerySyntaxError("empty category list", token)
    return frozenset(result)


def parse_handle_filter(value: str, token: str = "") -> Tuple[int, int]:
    value = value.strip()
    if "-" in value:
        left, right = value.split("-", 1)
        low = _parse_int(left, token)
        high = _parse_int(right, token)
        if low > high:
            low, high = high, low
    else:
        low = high = _parse_int(value, token)
    if not 0 <= low <= 0xFFFF or not 0 <= high <= 0xFFFF:
        raise QuerySyntaxError("ATT handle must be 0..0xFFFF", token)
    return low, high


def parse_uuid_filter(value: str, token: str = "") -> GattUuidFilter:
    try:
        return GattUuidFilter.parse(value)
    except ValueError as exc:
        raise QuerySyntaxError(str(exc), token)


def parse_regex_filter(value: str, token: str = "") -> RegexFilter:
    try:
        return RegexFilter.parse(value)
    except ValueError as exc:
        raise QuerySyntaxError(str(exc), token)


def _parse_status(value: str, token: str) -> StatusPredicate:
    value = value.strip()
    if value.startswith("!="):
        return StatusPredicate(QueryStatusOp.NE, _parse_int(value[2:], token))
    if value.startswith("="):
        return StatusPredicate(QueryStatusOp.EQ, _parse_int(value[1:], token))
    if value.startswith(">"):
        # "status > 0" is the common intent; treat as non-zero
        return StatusPredicate(QueryStatusOp.NONZERO)
    return StatusPredicate(QueryStatusOp.EQ, _parse_int(value, token))


def _parse_length(value: str, token: str) -> Tuple[Optional[int], Optional[int]]:
    value = value.strip()
    for op in (">=", "<=", ">", "<"):
        if value.startswith(op):
            number = _parse_int(value[len(op):], token)
            if op == ">=":
                return number, None
            if op == "<=":
                return None, number
            if op == ">":
                return number + 1, None
            return None, number - 1
    if "-" in value:
        left, right = value.split("-", 1)
        return _parse_int(left, token), _parse_int(right, token)
    number = _parse_int(value, token)
    return number, number


def _parse_time(value: str, token: str) -> Tuple[TimeRange, bool]:
    value = value.strip()
    absolute = False
    if value.startswith("@"):
        absolute = True
        value = value[1:]

    def to_ns(part: str) -> int:
        try:
            return int(float(part) * 1_000_000_000)
        except ValueError:
            raise QuerySyntaxError("bad time value %r" % part, token)

    relative = not absolute
    for op in (">=", "<=", ">", "<"):
        if value.startswith(op):
            number = to_ns(value[len(op):])
            if op == ">=":
                return TimeRange(start_ns=number, start_relative=relative,
                                 end_relative=relative), relative
            if op == "<=":
                return TimeRange(end_ns=number, start_relative=relative,
                                 end_relative=relative), relative
            if op == ">":
                return TimeRange(start_ns=number + 1, start_relative=relative,
                                 end_relative=relative), relative
            return TimeRange(end_ns=max(0, number - 1), start_relative=relative,
                             end_relative=relative), relative
    if "-" in value:
        left, right = value.split("-", 1)
        return TimeRange(start_ns=to_ns(left), end_ns=to_ns(right),
                         start_relative=relative, end_relative=relative), relative
    start = to_ns(value)
    return TimeRange(start_ns=start, start_relative=relative,
                     end_relative=relative), relative


def _parse_absolute_time(value: str, token: str) -> int:
    value = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        try:
            return int(Decimal(value) * 1_000_000_000)
        except InvalidOperation:
            raise QuerySyntaxError("bad absolute time %r" % value, token)
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = _dt.datetime.fromisoformat(text)
    except ValueError:
        raise QuerySyntaxError("bad absolute time %r (ISO-8601 or @unix)" % value,
                               token)
    if dt.tzinfo is None:
        # Naive timestamps are UTC so the same command matches the same rows
        # on every machine.  Use an explicit Z/+08:00 for other zones.
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def parse_time_bound(text: str, token: str = "") -> Tuple[int, bool]:
    """Parse one time bound -> (ns, relative_to_first_record)."""
    value = text.strip()
    if not value:
        raise QuerySyntaxError("empty time bound", token)
    absolute = False
    if value.startswith("@"):
        absolute = True
        value = value[1:]
    elif re.match(r"^\d{4}-\d{2}-\d{2}", value):
        absolute = True
    if absolute:
        return _parse_absolute_time(value, token), False
    lower = value.lower()
    if lower.startswith("+"):
        value = value[1:]
        lower = lower[1:]
    unit = 1_000_000_000
    if lower.endswith("ms"):
        value = value[:-2]
        unit = 1_000_000
    elif lower.endswith("us"):
        value = value[:-2]
        unit = 1_000
    elif lower.endswith("s"):
        value = value[:-1]
    elif lower.endswith("m"):
        value = value[:-1]
        unit = 60_000_000_000
    elif lower.endswith("h"):
        value = value[:-1]
        unit = 3_600_000_000_000
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise QuerySyntaxError("bad relative time %r" % text, token)
    if number < 0:
        raise QuerySyntaxError("relative time must be >= 0", token)
    return int(number * unit), True


def apply_time_bounds(query: LogQuery, from_text: str = "",
                      to_text: str = "") -> LogQuery:
    """Override the query's time bounds from UI/CLI fields."""
    from_text = (from_text or "").strip()
    to_text = (to_text or "").strip()
    if not from_text and not to_text:
        return query
    current = query.time_range or TimeRange()
    start_ns = current.start_ns
    start_rel = current.start_relative
    end_ns = current.end_ns
    end_rel = current.end_relative
    if from_text:
        start_ns, start_rel = parse_time_bound(from_text, from_text)
    if to_text:
        end_ns, end_rel = parse_time_bound(to_text, to_text)
    if (start_ns is not None and end_ns is not None
            and start_rel == end_rel and start_ns >= end_ns):
        raise QuerySyntaxError("time range start must be before end", from_text or to_text)
    return query.replace(
        time_range=TimeRange(start_ns=start_ns, end_ns=end_ns,
                             start_relative=start_rel, end_relative=end_rel),
        time_relative=start_rel,
    )


def parse_query(text: str) -> LogQuery:
    """Parse user input; raises QuerySyntaxError on malformed input."""
    tokens = _tokenize(text or "")
    text_terms: List[str] = []
    categories = frozenset()
    direction: Optional[Direction] = None
    handle: Optional[int] = None
    epoch_id: Optional[int] = None
    address: Optional[AddressFilter] = None
    status: Optional[StatusPredicate] = None
    time_range: Optional[TimeRange] = None
    time_relative = True
    length_min: Optional[int] = None
    length_max: Optional[int] = None
    truncated: Optional[bool] = None
    opcode: Optional[int] = None
    event_code: Optional[int] = None
    att_opcode: Optional[int] = None
    att_handle: Optional[int] = None
    att_handle_max: Optional[int] = None
    gatt_uuid: Optional[GattUuidFilter] = None
    value_regex: Optional[RegexFilter] = None
    packet_regex: Optional[RegexFilter] = None
    subtype: Optional[int] = None
    cid: Optional[int] = None
    deep = False

    for token in tokens:
        if token.lower() == "deep":
            deep = True
            continue

        # t@<unix-seconds> has no colon
        if token.lower().startswith("t@") or token.lower().startswith("time@"):
            at = token.index("@")
            time_range, time_relative = _parse_time(token[at:], token)
            continue

        # status!=0 has no colon
        if token.lower().startswith("status!="):
            status = _parse_status(token[len("status"):], token)
            continue
        if token.lower().startswith("status="):
            status = _parse_status(token[len("status"):], token)
            continue

        key: Optional[str] = None
        value: str = ""
        if ":" in token:
            left, right = token.split(":", 1)
            if left.lower() in _KNOWN_KEYS:
                key, value = left.lower(), right
            elif _ADDRESS_RE.match(token):
                address = AddressFilter.parse(token)
                continue
            else:
                suggestions = difflib.get_close_matches(
                    left.lower(), sorted(_KNOWN_KEYS), n=2)
                hint = ("; did you mean %s?" % " or ".join(suggestions)
                        if suggestions else "")
                raise QuerySyntaxError(
                    "unknown key %r%s (see Help > 查询语法)" % (left, hint), token)

        if key is None:
            text_terms.append(token)
            continue

        if key in ("cat", "category"):
            categories = _parse_categories(value, token)
        elif key in ("dir", "direction"):
            try:
                direction = _DIRECTION_ALIASES[value.strip().lower()]
            except KeyError:
                raise QuerySyntaxError("unknown direction %r" % value, token)
        elif key == "handle":
            handle = _parse_int(value, token)
        elif key == "epoch":
            epoch_id = _parse_int(value, token)
        elif key in ("addr", "address"):
            address = AddressFilter.parse(value)
        elif key == "opcode":
            opcode = _parse_int(value, token)
        elif key == "event":
            event_code = _parse_int(value, token)
        elif key in ("att", "att_opcode", "ao"):
            att_opcode = _parse_int(value, token)
        elif key in ("att_handle", "ah"):
            att_handle, att_handle_max = parse_handle_filter(value, token)
        elif key == "uuid":
            gatt_uuid = parse_uuid_filter(value, token)
        elif key in ("value", "data"):
            value_regex = parse_regex_filter(value, token)
        elif key in ("regex", "packet", "packet_regex"):
            packet_regex = parse_regex_filter(value, token)
        elif key in ("sub", "subtype"):
            subtype = _parse_int(value, token)
        elif key == "cid":
            cid = _parse_int(value, token)
        elif key == "status":
            status = _parse_status(value, token)
        elif key in ("t", "time"):
            time_range, time_relative = _parse_time(value, token)
        elif key in ("since", "from", "after"):
            bound_ns, bound_rel = parse_time_bound(value, token)
            if time_range is None:
                time_range = TimeRange()
            time_range = TimeRange(
                start_ns=bound_ns, end_ns=time_range.end_ns,
                start_relative=bound_rel,
                end_relative=time_range.end_relative,
            )
            time_relative = bound_rel
        elif key in ("until", "to", "before"):
            bound_ns, bound_rel = parse_time_bound(value, token)
            if time_range is None:
                time_range = TimeRange()
            time_range = TimeRange(
                start_ns=time_range.start_ns, end_ns=bound_ns,
                start_relative=time_range.start_relative,
                end_relative=bound_rel,
            )
            time_relative = bound_rel
        elif key in ("len", "length"):
            length_min, length_max = _parse_length(value, token)
        elif key in ("truncated", "trunc"):
            low = value.strip().lower()
            if low in ("1", "true", "yes", "on", "any"):
                truncated = True
            elif low in ("0", "false", "no", "off"):
                truncated = False
            else:
                raise QuerySyntaxError("truncated expects true/false", token)
        elif key == "deep":
            deep = value.strip().lower() in ("1", "on", "true", "yes", "")
        else:  # pragma: no cover - _KNOWN_KEYS and branches must stay in sync
            raise QuerySyntaxError("unknown key %r" % key, token)

    if time_range is not None and time_range.is_empty:
        raise QuerySyntaxError("time range start must be before end", text or "")

    return LogQuery(
        text=text or "",
        text_terms=tuple(text_terms),
        categories=categories,
        direction=direction,
        handle=handle,
        epoch_id=epoch_id,
        address=address,
        status=status,
        time_range=time_range,
        time_relative=time_relative,
        length_min=length_min,
        length_max=length_max,
        truncated=truncated,
        opcode=opcode,
        event_code=event_code,
        att_opcode=att_opcode,
        att_handle=att_handle,
        att_handle_max=att_handle_max,
        gatt_uuid=gatt_uuid,
        value_regex=value_regex,
        packet_regex=packet_regex,
        subtype=subtype,
        cid=cid,
        deep=deep,
    )
