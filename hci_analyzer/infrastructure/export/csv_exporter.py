"""Streaming CSV exporter (stdlib csv module).

Writes to ``<path>.part`` and atomically replaces the target on success, so a
cancelled or failed export never leaves a truncated file that looks valid.
Memory usage is O(1) in the number of rows.
"""
from __future__ import annotations

import csv
import os
from typing import Iterable, NamedTuple, Optional, Sequence

from ...domain.ports import CancelCheck, ProgressCallback


class CsvWriteResult(NamedTuple):
    path: str
    rows: int
    bytes_written: int
    cancelled: bool


class CsvExporter:
    def __init__(self, bom: bool = False, progress_every: int = 5000) -> None:
        self.bom = bom
        self.progress_every = max(1, progress_every)

    def export(
        self,
        path: str,
        header: Sequence[str],
        rows: Iterable[Sequence[object]],
        progress: Optional[ProgressCallback] = None,
        cancelled: Optional[CancelCheck] = None,
        total: int = -1,
    ) -> CsvWriteResult:
        target = os.path.abspath(path)
        part = target + ".part"
        written = 0
        try:
            with open(part, "w", encoding="utf-8", newline="") as handle:
                if self.bom:
                    handle.write("\ufeff")
                writer = csv.writer(handle, delimiter=",", quotechar='"',
                                    quoting=csv.QUOTE_MINIMAL)
                writer.writerow(header)
                for written, row in enumerate(rows, start=1):
                    writer.writerow(row)
                    if written % self.progress_every == 0:
                        if progress is not None:
                            progress("export", written, total)
                        if cancelled is not None and cancelled():
                            handle.flush()
                            raise _Cancelled()
            os.replace(part, target)
            return CsvWriteResult(
                path=target,
                rows=written,
                bytes_written=os.path.getsize(target),
                cancelled=False,
            )
        except _Cancelled:
            _safe_remove(part)
            return CsvWriteResult(path=target, rows=written, bytes_written=0,
                                  cancelled=True)
        except BaseException:
            _safe_remove(part)
            raise


class _Cancelled(Exception):
    pass


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        pass
