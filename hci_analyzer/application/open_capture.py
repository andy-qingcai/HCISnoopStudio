"""OpenCapture use case."""
from __future__ import annotations

import time
from typing import Optional

from ..domain.ports import CancelCheck, CaptureRepository, ProgressCallback
from .dto import OpenResult
from .session import CaptureSession


class OpenCapture:
    def __init__(self, repository: CaptureRepository) -> None:
        self.repository = repository

    def execute(
        self,
        path: str,
        progress: Optional[ProgressCallback] = None,
        cancelled: Optional[CancelCheck] = None,
    ) -> OpenResult:
        start = time.perf_counter()
        capture = self.repository.open(path, progress=progress, cancelled=cancelled)
        elapsed = (time.perf_counter() - start) * 1000.0
        session = CaptureSession(capture, self.repository, elapsed_ms=elapsed)
        return OpenResult(session=session, info=session.info())
