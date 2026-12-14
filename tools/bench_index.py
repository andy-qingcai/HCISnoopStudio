"""Synthetic large-capture benchmark (stdlib only).

    python3 tools/bench_index.py --records 1000000
"""
from __future__ import annotations

import argparse
import os
import resource
import struct
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hci_analyzer.application.export_records import (  # noqa: E402
    ExportColumn, ExportRecords, ExportScope,
)
from hci_analyzer.application.get_detail import GetRecordDetail  # noqa: E402
from hci_analyzer.application.open_capture import OpenCapture  # noqa: E402
from hci_analyzer.application.query_records import QueryRecords  # noqa: E402
from hci_analyzer.domain.services.query_parser import parse_query  # noqa: E402
from hci_analyzer.infrastructure.btsnoop.repository import BtsnoopCaptureRepository  # noqa: E402
from hci_analyzer.infrastructure.export.csv_exporter import CsvExporter  # noqa: E402
from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us  # noqa: E402


def build(records: int) -> BtsnoopBuilder:
    builder = BtsnoopBuilder()
    base = year0_us(1_767_000_000.0)
    handle = 0x0040
    # Connection Complete so ACL records get an address.
    builder.le_connection_complete(base, handle, "AA:BB:CC:DD:EE:FF", role=1)
    value = b"\x10\x20\x30\x40"
    att = bytes([0x1B]) + struct.pack("<H", 0x0012) + value
    for i in range(records - 1):
        ts = base + i * 1000
        bucket = i % 10
        if bucket < 4:
            builder.att(ts, handle, 0x0004, 0x1B,
                        struct.pack("<H", 0x0012) + value, direction_tx=False)
        elif bucket < 7:
            builder.command(ts, 0x200A, b"\x01")
        elif bucket < 9:
            builder.command_complete(ts, 0x200A)
        else:
            builder.le_advertising_report(ts, "11:22:33:44:55:66")
    return builder


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--records", type=int, default=200_000)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()

    print("building %d records..." % args.records)
    start = time.perf_counter()
    builder = build(args.records)
    data = builder.to_bytes()
    build_s = time.perf_counter() - start
    fd, path = tempfile.mkstemp(suffix=".btsnoop")
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    print("built %.1f MB in %.2f s" % (len(data) / 1e6, build_s))

    repo = BtsnoopCaptureRepository()
    t0 = time.perf_counter()
    result = OpenCapture(repo).execute(path)
    index_s = time.perf_counter() - t0
    session = result.session
    print("index: %.2f s (%.0f records/s, %.1f MB/s)" % (
        index_s, args.records / index_s, len(data) / 1e6 / index_s))

    for query_text in ("att", "status!=0", "handle:0x40", "opcode:0x200a",
                       "cat:att"):
        query = parse_query(query_text)
        t0 = time.perf_counter()
        res = session.matcher.execute(session.capture.index, query)
        elapsed = time.perf_counter() - t0
        print("query %-16r %7d hits  %.3f s" % (query_text, res.total, elapsed))

    t0 = time.perf_counter()
    page = QueryRecords(session).execute(parse_query("att"), page=0, page_size=1000)
    print("page(1000): %.1f ms (%d rows)" % (
        (time.perf_counter() - t0) * 1000, len(page.rows)))

    t0 = time.perf_counter()
    for i in range(200):
        GetRecordDetail().execute(session, i + 1)
    print("detail x200: %.1f ms (%.2f ms each)" % (
        (time.perf_counter() - t0) * 1000, (time.perf_counter() - t0) * 1000 / 200))

    out = path + ".csv"
    t0 = time.perf_counter()
    use_case = ExportRecords(CsvExporter())
    report = use_case.execute(
        session, ExportScope.FILTERED, out,
        columns=(ExportColumn.INDEX, ExportColumn.TIME_UTC,
                 ExportColumn.CATEGORY, ExportColumn.SUMMARY),
        query=parse_query("att"))
    export_s = time.perf_counter() - t0
    print("csv export: %d rows in %.2f s (%.0f rows/s, %.1f MB)" % (
        report.rows, export_s, report.rows / export_s,
        report.bytes_written / 1e6))

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        rss_mb = rss / 1e6
    else:
        rss_mb = rss / 1024.0
    print("peak RSS: %.0f MB" % rss_mb)

    repo.close()
    os.remove(out)
    if not args.keep:
        os.remove(path)
    else:
        print("kept", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
