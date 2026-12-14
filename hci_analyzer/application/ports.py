"""Application-level ports implemented by infrastructure."""
from __future__ import annotations

from typing import Any, Iterable, Optional, Protocol, Sequence

from ..domain.ports import CancelCheck, ProgressCallback


class CsvExportPort(Protocol):
    def export(
        self,
        path: str,
        header: Sequence[str],
        rows: Iterable[Sequence[object]],
        progress: Optional[ProgressCallback] = None,
        cancelled: Optional[CancelCheck] = None,
        total: int = -1,
    ) -> Any:
        """Stream rows to ``path``; returns an object with path/rows/bytes_written/cancelled."""
        ...
