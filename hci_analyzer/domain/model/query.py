"""Query value objects and query results."""
from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Optional, Sequence, Tuple

from .enums import Direction, PacketCategory, QueryStatusOp, SortKey
from .gatt import GattUuidFilter, RegexFilter
from .values import BtAddress, TimeRange


@dataclass(frozen=True)
class AddressFilter:
    """Bluetooth address filter; prefix (1..12 hex digits) is allowed."""

    prefix_hex: str

    def __post_init__(self) -> None:
        normalized = self.prefix_hex.replace(":", "").replace("-", "").upper()
        if not normalized or len(normalized) > 12:
            raise ValueError("address filter must have 1..12 hex digits")
        int(normalized, 16)  # raises ValueError on non-hex input
        object.__setattr__(self, "prefix_hex", normalized)

    @classmethod
    def parse(cls, text: str) -> "AddressFilter":
        return cls(text)

    def matches(self, address: BtAddress) -> bool:
        return address.hex().startswith(self.prefix_hex)

    def __str__(self) -> str:
        raw = self.prefix_hex
        return ":".join(raw[i:i + 2] for i in range(0, len(raw), 2))


@dataclass(frozen=True)
class StatusPredicate:
    op: QueryStatusOp
    value: int = 0

    def matches(self, status: int) -> bool:
        if self.op is QueryStatusOp.NONZERO:
            return status > 0
        if self.op is QueryStatusOp.EQ:
            return status == self.value
        return status != self.value

    def __str__(self) -> str:
        if self.op is QueryStatusOp.NONZERO:
            return "!=0"
        if self.op is QueryStatusOp.EQ:
            return "=%d" % self.value
        return "!=%d" % self.value


@dataclass(frozen=True)
class LogQuery:
    """Immutable query. All populated conditions are ANDed together.

    ``text`` keeps the raw user input for display; ``text_terms`` holds the
    terms that must all appear (quoted phrases stay as one term).  Bare terms
    are ANDed, which matches user expectation better than a single phrase.
    """

    text: str = ""
    text_terms: Tuple[str, ...] = ()
    categories: FrozenSet[PacketCategory] = frozenset()
    direction: Optional[Direction] = None
    handle: Optional[int] = None
    epoch_id: Optional[int] = None
    att_handle: Optional[int] = None
    att_handle_max: Optional[int] = None
    address: Optional[AddressFilter] = None
    status: Optional[StatusPredicate] = None
    time_range: Optional[TimeRange] = None
    time_relative: bool = True
    length_min: Optional[int] = None
    length_max: Optional[int] = None
    truncated: Optional[bool] = None
    opcode: Optional[int] = None
    event_code: Optional[int] = None
    att_opcode: Optional[int] = None
    subtype: Optional[int] = None
    cid: Optional[int] = None
    gatt_uuid: Optional[GattUuidFilter] = None
    value_regex: Optional[RegexFilter] = None
    packet_regex: Optional[RegexFilter] = None
    deep: bool = False
    sort: SortKey = SortKey.INDEX
    descending: bool = False

    @property
    def is_empty(self) -> bool:
        return not any(
            (
                self.text_terms,
                self.categories,
                self.direction is not None,
                self.handle is not None,
                self.epoch_id is not None,
                self.att_handle is not None,
                self.address is not None,
                self.status is not None,
                self.time_range is not None,
                self.length_min is not None,
                self.length_max is not None,
                self.truncated is not None,
                self.opcode is not None,
                self.event_code is not None,
                self.att_opcode is not None,
                self.subtype is not None,
                self.cid is not None,
                self.gatt_uuid is not None,
                self.value_regex is not None,
                self.packet_regex is not None,
                self.deep,
            )
        )

    @property
    def has_structured_conditions(self) -> bool:
        return any(
            (
                self.categories,
                self.direction is not None,
                self.handle is not None,
                self.epoch_id is not None,
                self.att_handle is not None,
                self.address is not None,
                self.status is not None,
                self.time_range is not None,
                self.length_min is not None,
                self.length_max is not None,
                self.truncated is not None,
                self.opcode is not None,
                self.event_code is not None,
                self.att_opcode is not None,
                self.subtype is not None,
                self.cid is not None,
                self.gatt_uuid is not None,
                self.value_regex is not None,
                self.packet_regex is not None,
            )
        )

    @property
    def needs_payload(self) -> bool:
        """True when matching requires reading record payloads."""
        return bool(
            self.deep
            or self.value_regex is not None
            or self.packet_regex is not None
            or (self.gatt_uuid is not None and self.gatt_uuid.needs_payload)
        )

    @property
    def att_only(self) -> bool:
        """UUID/value filters only make sense for ATT-bearing records."""
        return self.gatt_uuid is not None or self.value_regex is not None

    def with_text(self, text: str) -> "LogQuery":
        return _replace(self, text=text, text_terms=tuple(text.split()))

    def with_deep(self, deep: bool) -> "LogQuery":
        return _replace(self, deep=deep)

    def replace(self, **changes) -> "LogQuery":
        """Return a copy with selected fields replaced (used by the UI)."""
        return _replace(self, **changes)

    def describe(self) -> str:
        parts = []
        if self.text_terms:
            parts.append("text=%r" % " ".join(self.text_terms))
        if self.categories:
            parts.append(
                "cat=" + ",".join(sorted(c.name for c in self.categories))
            )
        if self.direction is not None:
            parts.append("dir=" + self.direction.short.lower())
        if self.handle is not None:
            parts.append("handle=0x%04X" % self.handle)
        if self.epoch_id is not None:
            parts.append("epoch=%d" % self.epoch_id)
        if self.att_handle is not None:
            if self.att_handle_max is not None and self.att_handle_max != self.att_handle:
                parts.append("att_handle=0x%04X-0x%04X" % (
                    self.att_handle, self.att_handle_max))
            else:
                parts.append("att_handle=0x%04X" % self.att_handle)
        if self.address is not None:
            parts.append("addr=" + str(self.address))
        if self.status is not None:
            parts.append("status" + str(self.status))
        if self.time_range is not None:
            parts.append("t=" + str(self.time_range))
        if self.length_min is not None or self.length_max is not None:
            parts.append(
                "len=[%s,%s]"
                % (
                    "" if self.length_min is None else self.length_min,
                    "" if self.length_max is None else self.length_max,
                )
            )
        if self.truncated is not None:
            parts.append("truncated=%s" % ("true" if self.truncated else "false"))
        if self.opcode is not None:
            parts.append("opcode=0x%04X" % self.opcode)
        if self.event_code is not None:
            parts.append("event=0x%02X" % self.event_code)
        if self.att_opcode is not None:
            parts.append("att=0x%02X" % self.att_opcode)
        if self.subtype is not None:
            parts.append("sub=0x%02X" % self.subtype)
        if self.cid is not None:
            parts.append("cid=0x%04X" % self.cid)
        if self.gatt_uuid is not None:
            parts.append(str(self.gatt_uuid))
        if self.value_regex is not None:
            parts.append("value:%s" % self.value_regex)
        if self.packet_regex is not None:
            parts.append("regex:%s" % self.packet_regex)
        if self.deep:
            parts.append("deep")
        return " ".join(parts) if parts else "(all records)"


def _replace(query: LogQuery, **changes) -> LogQuery:
    data = {
        "text": query.text,
        "text_terms": query.text_terms,
        "categories": query.categories,
        "direction": query.direction,
        "handle": query.handle,
        "epoch_id": query.epoch_id,
        "att_handle": query.att_handle,
        "att_handle_max": query.att_handle_max,
        "address": query.address,
        "status": query.status,
        "time_range": query.time_range,
        "time_relative": query.time_relative,
        "length_min": query.length_min,
        "length_max": query.length_max,
        "truncated": query.truncated,
        "opcode": query.opcode,
        "event_code": query.event_code,
        "att_opcode": query.att_opcode,
        "subtype": query.subtype,
        "cid": query.cid,
        "gatt_uuid": query.gatt_uuid,
        "value_regex": query.value_regex,
        "packet_regex": query.packet_regex,
        "deep": query.deep,
        "sort": query.sort,
        "descending": query.descending,
    }
    data.update(changes)
    return LogQuery(**data)


@dataclass(frozen=True)
class QueryResult:
    """Matched record indices plus metadata; ``indices`` is an array('I')."""

    indices: Sequence[int]
    total: int
    elapsed_ms: float = 0.0
    deep_scanned: int = 0
    cancelled: bool = False

    def __len__(self) -> int:
        return self.total


@dataclass(frozen=True)
class RecordPage:
    """One page of results, already sliced from QueryResult.indices."""

    indices: Tuple[int, ...]
    total: int
    page: int
    page_size: int

    @property
    def page_count(self) -> int:
        if self.total <= 0:
            return 1
        return (self.total + self.page_size - 1) // self.page_size

    @property
    def start_ordinal(self) -> int:
        return self.page * self.page_size

    @property
    def is_empty(self) -> bool:
        return self.total == 0

    @property
    def has_previous(self) -> bool:
        return self.page > 0

    @property
    def has_next(self) -> bool:
        return self.page + 1 < self.page_count

    def clamp_page(self, page: int) -> int:
        return max(0, min(page, self.page_count - 1))
