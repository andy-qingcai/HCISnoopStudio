"""Command-line interface (also used for headless smoke tests)."""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
from typing import List, Optional

from ..application.dto import ExportReport
from ..application.export_records import (
    DEFAULT_COLUMNS,
    ExportColumn,
    ExportRecords,
    ExportScope,
)
from ..application.get_detail import GetRecordDetail
from ..application.open_capture import OpenCapture
from ..application.query_records import QueryRecords
from ..application.timefmt import format_duration_ms, format_span, format_utc_iso
from ..domain.errors import DomainError
from ..domain.services.query_parser import apply_time_bounds, parse_query
from ..infrastructure.btsnoop.btsnooz import decode_btsnooz_file
from ..infrastructure.btsnoop.folder import scan_path
from ..infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from .. import __version__
from ..infrastructure.export.csv_exporter import CsvExporter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hci_analyzer",
        description="Android Bluetooth HCI (btsnoop) log analyzer "
                    "(files, folders, bugreport zips, btsnooz)",
    )
    parser.add_argument("--version", action="version",
                        version="hci_analyzer %s" % __version__)
    sub = parser.add_subparsers(dest="command")

    gui = sub.add_parser("gui", help="open the tkinter GUI (default)")
    gui.add_argument("path", nargs="?", help="capture file, folder, zip or gz")

    info = sub.add_parser("info", help="print capture metadata and statistics")
    info.add_argument("path")
    info.add_argument("--json", action="store_true", help="machine-readable output")
    info.add_argument("--no-dedupe", action="store_true",
                      help="do not deduplicate rotated logs")
    info.add_argument("--progress", choices=("auto", "never"), default="auto")
    info.add_argument("--quiet", action="store_true")

    scan = sub.add_parser("scan", help="list HCI capture files under a path")
    scan.add_argument("path")
    scan.add_argument("--json", action="store_true", help="machine-readable output")
    scan.add_argument("--count", action="store_true",
                      help="count records per file (slower)")

    query = sub.add_parser("query", help="run a query and print matching records")
    query.add_argument("path")
    query.add_argument("--query", "-q", default="", help="query string (see docs)")
    query.add_argument("--from", dest="time_from", default="",
                       help="start bound: +1.5s / 1500ms / @unix / ISO time")
    query.add_argument("--to", dest="time_to", default="", help="end bound")
    query.add_argument("--page", type=int, default=0, help="0-based page")
    query.add_argument("--page-size", dest="page_size", type=int,
                       default=200, help="rows per page (default 200)")
    query.add_argument("--offset", type=int, default=None,
                       help="row offset (overrides --page)")
    query.add_argument("--limit", type=int, default=None,
                       help="max rows (overrides --page-size)")
    query.add_argument("--progress", choices=("auto", "never"), default="auto")
    query.add_argument("--quiet", action="store_true")
    query.add_argument("--time-style", default="utc",
                       choices=("utc", "local", "iso"))
    query.add_argument("--json", action="store_true", help="machine-readable output")
    query.add_argument("--no-dedupe", action="store_true")
    query.add_argument("--fail-empty", action="store_true",
                       help="exit 3 when nothing matches")

    export = sub.add_parser("export", help="export records to CSV")
    export.add_argument("path")
    export.add_argument("--out", required=True, help="output CSV path")
    export.add_argument("--query", "-q", default="", help="query string (see docs)")
    export.add_argument("--from", dest="time_from", default="", help="start bound")
    export.add_argument("--to", dest="time_to", default="", help="end bound")
    export.add_argument("--all", action="store_true", help="export all records")
    export.add_argument("--columns", default=None,
                        help="comma-separated columns (default: %s)"
                             % ",".join(c.value for c in DEFAULT_COLUMNS))
    export.add_argument("--bom", action="store_true", help="UTF-8 BOM for Excel")
    export.add_argument("--json", action="store_true", help="machine-readable report")
    export.add_argument("--no-dedupe", action="store_true")
    export.add_argument("--fail-empty", action="store_true",
                        help="exit 3 when nothing is exported")
    export.add_argument("--progress", choices=("auto", "never"), default="auto")
    export.add_argument("--quiet", action="store_true")

    snooz = sub.add_parser("btsnooz", help="decode a btsnooz/bugreport blob")
    snooz.add_argument("path")
    snooz.add_argument("--out", required=True, help="output .btsnoop path")

    sub.add_parser("selftest", help="run an end-to-end self test")
    return parser


def _open_repository(args) -> BtsnoopCaptureRepository:
    repository = BtsnoopCaptureRepository()
    repository.dedupe = not bool(getattr(args, "no_dedupe", False))
    return repository


def _open_progress(args):
    if (getattr(args, "progress", "auto") == "never"
            or getattr(args, "json", False)
            or getattr(args, "quiet", False)
            or not sys.stderr.isatty()):
        return None
    def callback(stage, done, total):
        if done and done % 50000 == 0:
            sys.stderr.write("\rindexing %d records" % done)
            sys.stderr.flush()
    return callback


def _query_with_time(args):
    query = parse_query(getattr(args, "query", "") or "")
    return apply_time_bounds(query, getattr(args, "time_from", ""),
                             getattr(args, "time_to", ""))


_COMMANDS = {"gui", "info", "scan", "query", "export", "btsnooz", "selftest"}


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    raw = list(argv) if argv is not None else sys.argv[1:]
    if raw and raw[0] not in _COMMANDS and not raw[0].startswith("-"):
        # Backward-compatible: `hci_analyzer file.log` opens the GUI.
        raw.insert(0, "gui")
    args = parser.parse_args(raw)
    command = args.command or "gui"
    try:
        if command == "gui":
            from .gui.app import run_gui

            return run_gui(getattr(args, "path", None))
        if command == "info":
            return cmd_info(args)
        if command == "scan":
            return cmd_scan(args)
        if command == "query":
            return cmd_query(args)
        if command == "export":
            return cmd_export(args)
        if command == "btsnooz":
            return cmd_btsnooz(args)
        if command == "selftest":
            return cmd_selftest()
    except DomainError as exc:
        if getattr(args, "json", False):
            print(json.dumps({
                "schema_version": "1.0", "ok": False, "command": command,
                "errors": [{"code": "domain_error", "message": str(exc)}],
            }, ensure_ascii=False))
        sys.stderr.write("error: %s\n" % exc)
        return 2
    except OSError as exc:
        if getattr(args, "json", False):
            print(json.dumps({
                "schema_version": "1.0", "ok": False, "command": command,
                "errors": [{"code": "os_error", "message": str(exc)}],
            }, ensure_ascii=False))
        sys.stderr.write("error: %s\n" % exc)
        return 2
    parser.print_help()
    return 1


def cmd_scan(args) -> int:
    result = scan_path(args.path, count=args.count)
    if args.json:
        result.update({
            "schema_version": "1.0", "ok": True, "command": "scan",
            "tool": {"name": "hci_analyzer", "version": __version__},
        })
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print("path: %s" % result["path"])
    print("files: %d, total: %.1f KB" % (
        result["file_count"], result["total_bytes"] / 1024.0))
    for entry in result["files"]:
        extra = ""
        if entry.get("kind") == "btsnoop":
            extra = " dlink=%s v%s" % (entry.get("datalink"), entry.get("version"))
            if "records" in entry:
                extra += " records=%d" % entry["records"]
        elif entry.get("error"):
            extra = " error=%s" % entry["error"]
        print("  %-40s %10d B%s" % (entry["name"], entry["bytes"], extra))
    for note in result.get("notes", []):
        print("  note: %s" % note)
    return 0


def cmd_query(args) -> int:
    # Validate query/time before paying the indexing cost.
    query = _query_with_time(args)
    repository = _open_repository(args)
    try:
        result = OpenCapture(repository).execute(
            args.path, progress=_open_progress(args))
        session = result.session
        reader = QueryRecords(session)
        result_set = reader.execute_result(query)
        page_size = args.limit if args.limit is not None else args.page_size
        offset = (args.offset if args.offset is not None
                  else args.page * page_size)
        rows = reader.rows_for(result_set, offset, page_size, args.time_style)
        total = result_set.total
        has_more = offset + len(rows) < total
        next_offset = offset + len(rows) if has_more else None
        page_count = ((total + page_size - 1) // page_size) if page_size else 0
        if args.json:
            index_arrays = session.capture.index
            json_rows = []
            for row in rows:
                handle = index_arrays.handles[row.index]
                att_handle = index_arrays.att_handles[row.index]
                status = index_arrays.statuses[row.index]
                subtype_code = index_arrays.subtypes[row.index]
                uuids = []
                for value in (index_arrays.uuid16s[row.index],
                              index_arrays.service_uuid16s[row.index]):
                    if value >= 0:
                        label = "0x%04X" % value
                        if label not in uuids:
                            uuids.append(label)
                json_rows.append({
                    "file": row.source_file,
                    "index": row.index,
                    "time_utc": format_utc_iso(row.time_ns),
                    "time_unix_ns": row.time_ns,
                    "time_rel_ms": float(row.rel_text),
                    "direction": row.direction,
                    "packet_type": row.packet_type,
                    "category": row.category.name,
                    "subtype": row.subtype,
                    "att_opcode": subtype_code
                    if row.category.name.startswith("ACL_ATT") else None,
                    "handle": handle if handle >= 0 else None,
                    "handle_text": row.handle,
                    "att_handle": att_handle if att_handle >= 0 else None,
                    "att_handle_text": row.att_handle,
                    "status": status if status >= 0 else None,
                    "status_text": row.status,
                    "gatt_uuid": uuids,
                    "length": row.length,
                    "truncated": row.truncated,
                    "summary": row.summary,
                })
            payload = {
                "schema_version": "1.0",
                "ok": True,
                "command": "query",
                "tool": {"name": "hci_analyzer", "version": __version__},
                "path": session.capture.id.path,
                "records": session.capture.record_count,
                "matched": total,
                "offset": offset,
                "limit": page_size,
                "returned": len(rows),
                "has_more": has_more,
                "next_offset": next_offset,
                "page": offset // page_size if page_size else 0,
                "page_size": page_size,
                "page_count": page_count,
                "elapsed_ms": round(result_set.elapsed_ms, 1),
                "query": query.describe(),
                "rows": json_rows,
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        elif not args.quiet:
            for row in rows:
                print("%8d  %s  %s  %-7s %-13s %-7s %-7s %s" % (
                    row.index, row.time_text, row.direction.rjust(2),
                    row.packet_type[:7], row.category.name[:13],
                    row.handle, row.att_handle, row.summary))
            print("-- matched %d, offset %d, returned %d, %s" % (
                total, offset, len(rows),
                format_duration_ms(result_set.elapsed_ms)), file=sys.stderr)
        if args.fail_empty and total == 0:
            return 3
        return 0
    finally:
        repository.close()


def cmd_info(args) -> int:
    repository = _open_repository(args)
    try:
        result = OpenCapture(repository).execute(
            args.path, progress=_open_progress(args))
        info = result.info
        if args.json:
            payload = {
                "schema_version": "1.0",
                "ok": True,
                "command": "info",
                "tool": {"name": "hci_analyzer", "version": __version__},
                "path": info.path,
                "size": info.size,
                "datalink": info.header.datalink,
                "datalink_label": info.header.datalink_label,
                "version": info.header.version,
                "records": info.record_count,
                "elapsed_ms": round(info.elapsed_ms, 1),
                "notes": list(info.notes),
                "first_ns": info.stats.first_ns,
                "last_ns": info.stats.last_ns,
                "duration_s": info.stats.duration_ns / 1_000_000_000.0,
                "connections": [
                    {
                        "handle": str(e.handle),
                        "address": e.address_label,
                        "role": e.role,
                        "start": e.start_index,
                        "end": e.end_index,
                        "evidence": e.evidence,
                    }
                    for e in info.connections
                ],
                "statistics": info.stats.as_dict(),
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0
        if args.quiet:
            return 0
        print("file      : %s" % info.path)
        print("size      : %d bytes" % info.size)
        print("format    : btsnoop v%d, datalink %d (%s)" % (
            info.header.version, info.header.datalink, info.header.datalink_label))
        print("records   : %d (indexed in %s)" % (
            info.record_count, format_duration_ms(info.elapsed_ms)))
        stats = info.stats
        print("span      : %d ns (%s)" % (stats.duration_ns,
                                          format_span(stats.duration_ns)))
        print("errors    : %d (records with status: %d)" % (
            stats.error_count, stats.status_count))
        print("truncated : %d record(s)" % stats.truncated_records)
        print("skipped   : %d malformed" % stats.skipped_records)
        print("drops     : %d" % stats.total_drops)
        print("connections:")
        for epoch in info.connections[:20]:
            print("  %s" % epoch)
        if len(info.connections) > 20:
            print("  ... %d more" % (len(info.connections) - 20))
        print("categories:")
        for category, count in stats.category_counts:
            print("  %-24s %d" % (category.label, count))
        if stats.top_commands:
            print("top commands:")
            for name, count in stats.top_commands[:10]:
                print("  %-40s %d" % (name, count))
        if stats.top_events:
            print("top events:")
            for name, count in stats.top_events[:10]:
                print("  %-40s %d" % (name, count))
        if stats.top_errors:
            print("top errors:")
            for name, count in stats.top_errors[:10]:
                print("  %-52s %d" % (name, count))
        if info.notes:
            print("notes:")
            for note in info.notes:
                print("  %s" % note)
        return 0
    finally:
        repository.close()


def cmd_export(args) -> int:
    query = _query_with_time(args)
    columns = _parse_columns(args.columns)
    repository = _open_repository(args)
    try:
        result = OpenCapture(repository).execute(
            args.path, progress=_open_progress(args))
        session = result.session
        exporter = CsvExporter(bom=args.bom)
        use_case = ExportRecords(exporter)
        scope = ExportScope.ALL if args.all else ExportScope.FILTERED

        def progress(stage, done, total):
            if (args.progress == "never" or args.quiet or args.json
                    or not sys.stderr.isatty()):
                return
            if total > 0 and done % 50000 == 0:
                sys.stderr.write("\r%s %d/%d" % (stage, done, total))
                sys.stderr.flush()

        report: ExportReport = use_case.execute(
            session, scope, args.out, columns=columns, query=query,
            progress=progress,
        )
        if report.cancelled:
            sys.stderr.write("export cancelled\n")
            return 1
        if args.json:
            print(json.dumps({
                "schema_version": "1.0",
                "ok": True,
                "command": "export",
                "tool": {"name": "hci_analyzer", "version": __version__},
                "path": report.path,
                "rows": report.rows,
                "bytes": report.bytes_written,
                "elapsed_ms": round(report.elapsed_ms, 1),
                "cancelled": report.cancelled,
            }, indent=2, ensure_ascii=False))
        elif not args.quiet:
            print("wrote %s: %d rows, %d bytes, %s" % (
                report.path, report.rows, report.bytes_written,
                format_duration_ms(report.elapsed_ms)))
        if args.fail_empty and report.rows == 0:
            return 3
        return 0
    finally:
        repository.close()


def _parse_columns(text: Optional[str]):
    if not text:
        return tuple(DEFAULT_COLUMNS)
    result = []
    for part in text.split(","):
        key = part.strip()
        if not key:
            continue
        try:
            result.append(ExportColumn(key))
        except ValueError:
            raise DomainError("unknown column %r; valid: %s" % (
                key, ", ".join(c.value for c in ExportColumn)))
    if not result:
        raise DomainError("no columns selected")
    return tuple(result)


def cmd_btsnooz(args) -> int:
    data = decode_btsnooz_file(args.path)
    if data is None:
        sys.stderr.write("error: %s is not a btsnooz blob or bugreport summary\n"
                         % args.path)
        return 2
    with open(args.out, "wb") as handle:
        handle.write(data)
    print("wrote %s: %d bytes" % (os.path.abspath(args.out), len(data)))
    return 0


# ---------------------------------------------------------------------------
# self test
# ---------------------------------------------------------------------------
def cmd_selftest() -> int:
    import csv
    from array import array

    from ..domain.services.query_matcher import QueryMatcher

    def check(condition, message):
        if not condition:
            raise AssertionError(message)

    def record(ts, flags, data):
        return struct.pack(">IIIIQ", len(data), len(data), flags, 0, ts) + data

    base = 0x00DCDDB30F2F8000 + 1_767_000_000_000_000
    records = bytearray()
    records += record(base, 0x02, bytes([1]) + struct.pack("<H", 0x0C03) + b"\x00")
    records += record(base + 1000, 0x03,
                      bytes([4, 0x0E, 4, 1]) + struct.pack("<H", 0x0C03) + b"\x00")
    records += record(base + 2000, 0x03,
                      bytes([4, 0x3E, 0x15, 1, 0])
                      + struct.pack("<H", 0x40) + bytes([1, 0])
                      + bytes.fromhex("665544332211")
                      + struct.pack("<HHH", 24, 0, 500) + b"\x00")
    att = bytes([0x52]) + struct.pack("<H", 0x0012) + b"\xAA\xBB"
    l2 = struct.pack("<HH", len(att), 4) + att
    acl = struct.pack("<HH", 0x40 | (0b10 << 12), len(l2)) + l2
    records += record(base + 3000, 0x00, bytes([2]) + acl)
    header = b"btsnoop\x00" + struct.pack(">II", 1, 1002)
    fd, path = tempfile.mkstemp(suffix=".btsnoop")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(header + records)
        repository = BtsnoopCaptureRepository()
        result = OpenCapture(repository).execute(path)
        session = result.session
        check(session.capture.record_count == 4,
              session.capture.record_count)
        check(len(session.capture.connections) == 1, "connection count")
        matcher = QueryMatcher(session.capture.connections)
        check(matcher.execute(session.capture.index, parse_query("att")).total == 1,
              "att query")
        check(matcher.execute(session.capture.index,
                              parse_query("att handle:0x40")).total == 1,
              "combined query")
        detail = GetRecordDetail().execute(session, 3)
        check("Write Command" in detail.summary, detail.summary)
        out = path + ".csv"
        try:
            ExportRecords(CsvExporter()).execute(
                session, ExportScope.ALL, out, columns=(
                    ExportColumn.INDEX, ExportColumn.SUMMARY,
                ))
            with open(out, "r", encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            check(len(rows) == 5, len(rows))
            check(rows[0][0] == "record", rows[0])
        finally:
            try:
                os.remove(out)
            except OSError:
                pass
        repository.close()
        print("selftest OK (open, query, detail, export)")
        return 0
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
