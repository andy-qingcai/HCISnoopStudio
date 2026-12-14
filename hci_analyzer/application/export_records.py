"""ExportRecords use case: project records to CSV rows and stream them out.

The exporter never materializes the result set; it iterates record indices
and projects only the selected columns.  Delta columns are computed over the
exported (matched) rows:

* ``delta_prev_ms``       - since the previous exported row
* ``delta_prev_group_ms`` - since the previous row in the same group
                            (connection epoch + ATT handle; for non-ATT or
                            handle-less records: epoch + category + subtype)
* ``delta_first_ms``      - since the first row in that group
* ``occurrence``          - 1-based ordinal within the group
"""
from __future__ import annotations

import time
from enum import Enum
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from ..domain.model.enums import PacketCategory, PacketType
from ..domain.model.query import LogQuery
from ..domain.ports import CancelCheck, ProgressCallback
from ..domain.services import tables
from .dto import ExportReport
from .payload_filter import AttInspector, RecordPayloadFilter
from .ports import CsvExportPort
from .session import CaptureSession
from .timefmt import format_local, format_relative, format_utc_iso


class ExportScope(str, Enum):
    ALL = "all"
    FILTERED = "filtered"
    SELECTED = "selected"


class ExportColumn(str, Enum):
    INDEX = "index"
    FILE = "file"
    TIME_UTC = "time_utc"
    TIME_LOCAL = "time_local"
    TIME_REL_MS = "time_rel_ms"
    DIRECTION = "direction"
    PACKET_TYPE = "packet_type"
    CATEGORY = "category"
    SUBTYPE = "subtype"
    OPCODE = "opcode"
    EVENT_CODE = "event_code"
    ATT_OPCODE = "att_opcode"
    HANDLE = "handle"
    ATT_HANDLE = "att_handle"
    ADDRESS = "address"
    L2CAP_CID = "l2cap_cid"
    GATT_UUID = "gatt_uuid"
    ATT_VALUE_HEX = "att_value_hex"
    STATUS = "status"
    LENGTH = "length"
    ORIG_LENGTH = "orig_length"
    TRUNCATED = "truncated"
    DROPS = "drops"
    SUMMARY = "summary"
    DELTA_PREV_MS = "delta_prev_ms"
    DELTA_PREV_GROUP_MS = "delta_prev_group_ms"
    DELTA_FIRST_MS = "delta_first_ms"
    OCCURRENCE = "occurrence"
    RAW_HEX = "raw_hex"


COLUMN_HEADERS = {
    ExportColumn.INDEX: "record",
    ExportColumn.FILE: "file",
    ExportColumn.TIME_UTC: "time_utc",
    ExportColumn.TIME_LOCAL: "time_local",
    ExportColumn.TIME_REL_MS: "time_rel_ms",
    ExportColumn.DIRECTION: "direction",
    ExportColumn.PACKET_TYPE: "packet_type",
    ExportColumn.CATEGORY: "category",
    ExportColumn.SUBTYPE: "subtype",
    ExportColumn.OPCODE: "opcode",
    ExportColumn.EVENT_CODE: "event_code",
    ExportColumn.ATT_OPCODE: "att_opcode",
    ExportColumn.HANDLE: "handle",
    ExportColumn.ATT_HANDLE: "att_handle",
    ExportColumn.ADDRESS: "address",
    ExportColumn.L2CAP_CID: "l2cap_cid",
    ExportColumn.GATT_UUID: "gatt_uuid",
    ExportColumn.ATT_VALUE_HEX: "att_value_hex",
    ExportColumn.STATUS: "status",
    ExportColumn.LENGTH: "length",
    ExportColumn.ORIG_LENGTH: "orig_length",
    ExportColumn.TRUNCATED: "truncated",
    ExportColumn.DROPS: "drops",
    ExportColumn.SUMMARY: "summary",
    ExportColumn.DELTA_PREV_MS: "delta_prev_ms",
    ExportColumn.DELTA_PREV_GROUP_MS: "delta_prev_group_ms",
    ExportColumn.DELTA_FIRST_MS: "delta_first_ms",
    ExportColumn.OCCURRENCE: "occurrence",
    ExportColumn.RAW_HEX: "raw_hex",
}

DEFAULT_COLUMNS = [
    ExportColumn.INDEX,
    ExportColumn.FILE,
    ExportColumn.TIME_UTC,
    ExportColumn.DIRECTION,
    ExportColumn.PACKET_TYPE,
    ExportColumn.CATEGORY,
    ExportColumn.SUBTYPE,
    ExportColumn.HANDLE,
    ExportColumn.ATT_HANDLE,
    ExportColumn.STATUS,
    ExportColumn.LENGTH,
    ExportColumn.SUMMARY,
    ExportColumn.DELTA_PREV_GROUP_MS,
]

_DELTA_KEYS = ("delta_prev_ms", "delta_prev_group_ms", "delta_first_ms",
               "occurrence")


class ExportRecords:
    def __init__(self, exporter: CsvExportPort) -> None:
        self.exporter = exporter

    def execute(
        self,
        session: CaptureSession,
        scope: ExportScope,
        path: str,
        columns: Sequence[ExportColumn] = tuple(DEFAULT_COLUMNS),
        query: Optional[LogQuery] = None,
        selected: Sequence[int] = (),
        progress: Optional[ProgressCallback] = None,
        cancelled: Optional[CancelCheck] = None,
    ) -> ExportReport:
        start = time.perf_counter()
        capture = session.capture
        if query is None:
            query = session.query
        indices = self._indices(session, scope, query, selected)
        total = len(indices) if hasattr(indices, "__len__") else -1
        headers = [COLUMN_HEADERS[col] for col in columns]
        rows = self._rows(session, indices, columns)
        result = self.exporter.export(
            path=path,
            header=headers,
            rows=rows,
            progress=progress,
            cancelled=cancelled,
            total=total,
        )
        elapsed = (time.perf_counter() - start) * 1000.0
        return ExportReport(
            path=result.path,
            rows=result.rows,
            bytes_written=result.bytes_written,
            cancelled=result.cancelled,
            elapsed_ms=elapsed,
        )

    def _indices(self, session: CaptureSession, scope: ExportScope,
                 query: LogQuery, selected: Sequence[int]):
        capture = session.capture
        if scope is ExportScope.ALL:
            # Lazy range keeps memory flat for 10M+ row exports.
            return range(capture.record_count)
        if scope is ExportScope.SELECTED:
            from array import array

            return array("I", sorted(int(i) for i in selected
                                     if 0 <= i < capture.record_count))
        # FILTERED: reuse the current result when a payload-aware search
        # produced it (re-running would need the same payload predicate).
        if query.needs_payload and query == session.query:
            return session.result.indices
        checker = (RecordPayloadFilter(session, query)
                   if query.needs_payload else None)
        return session.matcher.execute(capture.index, query,
                                       deep_check=checker).indices

    def _rows(self, session: CaptureSession, indices: Iterable[int],
              columns: Sequence[ExportColumn]) -> Iterable[Tuple[str, ...]]:
        capture = session.capture
        arrays = capture.index
        repository = session.repository
        base_ns = session.base_ns
        keys = tuple(col.value for col in columns)
        need_att = "gatt_uuid" in keys or "att_value_hex" in keys
        need_epoch = "address" in keys
        need_delta = any(key in keys for key in _DELTA_KEYS)
        inspector = AttInspector(session) if need_att else None

        prev_ts: Optional[int] = None
        groups: Dict[tuple, Tuple[int, int, int]] = {}

        for i in indices:
            ts = arrays.timestamps_ns[i]
            category = PacketCategory(arrays.categories[i])
            status = arrays.statuses[i]
            subtype = arrays.subtypes[i]
            att_handle = arrays.att_handles[i]
            epoch = capture.epoch_by_id(arrays.epoch_ids[i]) if need_epoch else None
            info = inspector.inspect(i) if inspector is not None else None

            delta_prev = None
            delta_group = None
            delta_first = None
            occurrence = 1
            if need_delta:
                if prev_ts is not None:
                    delta_prev = (ts - prev_ts) / 1_000_000.0
                # Include the ATT opcode/subtype so notifications are not
                # mixed with reads/writes on the same attribute handle.
                group_key = (
                    arrays.epoch_ids[i],
                    att_handle if att_handle >= 0 else -1,
                    int(category),
                    subtype,
                )
                state = groups.get(group_key)
                if state is None:
                    groups[group_key] = (ts, ts, 1)
                    delta_first = 0.0
                    occurrence = 1
                else:
                    first, last, count = state
                    delta_group = (ts - last) / 1_000_000.0
                    delta_first = (ts - first) / 1_000_000.0
                    occurrence = count + 1
                    groups[group_key] = (first, ts, occurrence)
                prev_ts = ts

            row: List[str] = []
            for key in keys:
                if key == "index":
                    row.append(str(i))
                elif key == "file":
                    row.append(repository.source_label(capture, i))
                elif key == "time_utc":
                    row.append(format_utc_iso(ts))
                elif key == "time_local":
                    row.append(format_local(ts))
                elif key == "time_rel_ms":
                    row.append(format_relative(ts, base_ns))
                elif key == "direction":
                    row.append("TX" if (arrays.flags[i] & 1) == 0 else "RX")
                elif key == "packet_type":
                    row.append(_packet_label(arrays.packet_types[i]))
                elif key == "category":
                    row.append(category.name)
                elif key == "subtype":
                    row.append(tables.subtype_name(int(category), subtype))
                elif key == "opcode":
                    row.append("0x%04X" % subtype
                               if arrays.packet_types[i] == PacketType.COMMAND else "")
                elif key == "event_code":
                    row.append("0x%02X" % subtype
                               if arrays.packet_types[i] == PacketType.EVENT else "")
                elif key == "att_opcode":
                    row.append("0x%02X" % subtype
                               if category is PacketCategory.ACL_ATT else "")
                elif key == "handle":
                    row.append("0x%04X" % arrays.handles[i] if arrays.handles[i] >= 0 else "")
                elif key == "att_handle":
                    row.append("0x%04X" % att_handle if att_handle >= 0 else "")
                elif key == "address":
                    row.append(str(epoch.address) if epoch is not None and epoch.address else "")
                elif key == "l2cap_cid":
                    row.append("0x%04X" % arrays.cids[i] if arrays.cids[i] >= 0 else "")
                elif key == "gatt_uuid":
                    labels = []
                    if info is not None:
                        labels.extend(uuid.label for uuid in info.uuids)
                    for mapped in (arrays.uuid16s[i], arrays.service_uuid16s[i]):
                        if mapped >= 0:
                            label = "0x%04X" % mapped
                            if label not in labels:
                                labels.append(label)
                    row.append("; ".join(labels))
                elif key == "att_value_hex":
                    row.append(info.value.hex().upper() if info is not None else "")
                elif key == "status":
                    row.append(str(status) if status >= 0 else "")
                elif key == "length":
                    row.append(str(arrays.lengths[i]))
                elif key == "orig_length":
                    row.append(str(arrays.orig_lengths[i]))
                elif key == "truncated":
                    row.append("1" if arrays.lengths[i] < arrays.orig_lengths[i] else "0")
                elif key == "drops":
                    row.append(str(arrays.drops[i]))
                elif key == "summary":
                    row.append(arrays.summary_at(i))
                elif key == "delta_prev_ms":
                    row.append(_delta(delta_prev))
                elif key == "delta_prev_group_ms":
                    row.append(_delta(delta_group))
                elif key == "delta_first_ms":
                    row.append(_delta(delta_first))
                elif key == "occurrence":
                    row.append(str(occurrence))
                elif key == "raw_hex":
                    row.append(repository.read_payload(capture, i).hex().upper())
                else:  # pragma: no cover - enum guards this
                    row.append("")
            yield tuple(row)


def _delta(value: Optional[float]) -> str:
    return "" if value is None else "%.3f" % value


def _packet_label(code: int) -> str:
    try:
        return PacketType(code).label
    except ValueError:
        return "0x%02X" % code
