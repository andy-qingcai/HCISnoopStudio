"""UI-agnostic application controller for the GUI.

It owns the session, query state, paging and background tasks.  The Tk window
implements ``GuiListener`` and only renders what the controller reports.
"""
from __future__ import annotations

import queue
from typing import Iterable, List, Optional, Protocol, Sequence, Set

from ...application.dto import (
    CaptureInfo,
    ConnectionRow,
    ExportReport,
    PageResult,
    RecordDetail,
)
from ...application.export_records import ExportColumn, ExportRecords, ExportScope
from ...application.get_detail import GetRecordDetail
from ...application.open_capture import OpenCapture
from ...application.query_records import QueryRecords
from ...application.session import CaptureSession
from ...domain.errors import QuerySyntaxError
from ...domain.model.enums import Direction, QueryStatusOp
from ...domain.model.query import LogQuery, StatusPredicate
from ...domain.services.query_parser import (
    apply_time_bounds, parse_handle_filter, parse_query, parse_regex_filter,
    parse_uuid_filter,
)
from ...infrastructure.btsnoop.repository import BtsnoopCaptureRepository
from ...infrastructure.export.csv_exporter import CsvExporter
from ...infrastructure.settings import SettingsStore
from .tasks import CancelledMsg, ErrorMsg, ProgressMsg, ResultMsg, Worker


class GuiListener(Protocol):
    def on_busy(self, busy: bool, label: str = "") -> None: ...
    def on_progress(self, stage: str, processed: int, total: int) -> None: ...
    def on_opened(self, info: CaptureInfo, connections: List[ConnectionRow]) -> None: ...
    def on_page(self, page: PageResult, query_text: str) -> None: ...
    def on_detail(self, detail: RecordDetail) -> None: ...
    def on_export(self, report: ExportReport) -> None: ...
    def on_error(self, stage: str, message: str) -> None: ...
    def on_cancelled(self, stage: str) -> None: ...
    def on_status(self, text: str) -> None: ...


class AppController:
    def __init__(self, listener: GuiListener, settings: Optional[SettingsStore] = None) -> None:
        self.listener = listener
        self.settings = settings or SettingsStore()
        self._messages: "queue.Queue[object]" = queue.Queue()
        self.worker = Worker(self._messages)
        self.worker.start()
        self.repository: Optional[BtsnoopCaptureRepository] = None
        self.session: Optional[CaptureSession] = None
        self.query = LogQuery()
        self.page_index = 0
        self.page_size = int(self.settings.get("page_size", 1000))
        self.time_style = str(self.settings.get("time_style", "utc"))
        self.selected: Set[int] = set()
        self._generation = 0
        self._query_generation = 0
        self._busy = False
        self._opening = False
        self._detail_index: Optional[int] = None
        self._pending_open = None

    # -- lifecycle -----------------------------------------------------
    def poll(self) -> None:
        for _ in range(200):
            try:
                message = self._messages.get_nowait()
            except queue.Empty:
                break
            if isinstance(message, ProgressMsg):
                self.listener.on_progress(message.stage, message.processed,
                                          message.total)
            elif isinstance(message, ResultMsg):
                self._handle_result(message)
            elif isinstance(message, ErrorMsg):
                self._set_busy(False)
                if message.task == "open":
                    self._opening = False
                    self._discard_pending_open()
                self.listener.on_error(message.task, message.message)
            elif isinstance(message, CancelledMsg):
                self._set_busy(False)
                if message.task == "open":
                    self._opening = False
                    self._discard_pending_open()
                self.listener.on_cancelled(message.task)

    def close(self) -> None:
        self.worker.shutdown()
        if self.repository is not None:
            self.repository.close()
            self.repository = None

    # -- use cases -----------------------------------------------------
    def open_path(self, path: str) -> None:
        if self._opening:
            return
        self._generation += 1
        generation = self._generation
        self._opening = True
        self.selected.clear()
        self.page_index = 0
        repo = BtsnoopCaptureRepository()

        def task(report, cancelled):
            return repo, OpenCapture(repo).execute(path, report, cancelled)

        self._pending_open = (generation, repo)
        self._set_busy(True, "Indexing\u2026")
        self.worker.submit("open", task)

    def apply_filters(
        self,
        text: str,
        categories: Iterable,
        direction: Optional[Direction],
        epoch_id: Optional[int],
        errors_only: bool,
        deep: bool,
        att_handle_text: str = "",
        uuid_text: str = "",
        value_text: str = "",
        packet_text: str = "",
        time_from_text: str = "",
        time_to_text: str = "",
    ) -> None:
        if self.session is None or self._opening:
            return
        try:
            query = parse_query(text)
        except QuerySyntaxError as exc:
            self.listener.on_error("query", str(exc))
            return
        changes = {}
        try:
            if att_handle_text.strip():
                low, high = parse_handle_filter(att_handle_text, att_handle_text)
                changes["att_handle"] = low
                changes["att_handle_max"] = high
            if uuid_text.strip():
                changes["gatt_uuid"] = parse_uuid_filter(uuid_text, uuid_text)
            if value_text.strip():
                changes["value_regex"] = parse_regex_filter(value_text, value_text)
            if packet_text.strip():
                changes["packet_regex"] = parse_regex_filter(packet_text, packet_text)
        except QuerySyntaxError as exc:
            self.listener.on_error("query", str(exc))
            return
        categories = frozenset(categories)
        if categories:
            changes["categories"] = categories
        if direction is not None:
            changes["direction"] = direction
        if epoch_id is not None:
            changes["epoch_id"] = epoch_id
        if errors_only:
            changes["status"] = StatusPredicate(QueryStatusOp.NONZERO)
        if deep:
            changes["deep"] = True
        try:
            query = query.replace(**changes)
            query = apply_time_bounds(query, time_from_text, time_to_text)
        except (ValueError, QuerySyntaxError) as exc:
            self.listener.on_error("query", str(exc))
            return
        self.query = query
        self.page_index = 0
        self.selected.clear()
        self._run_query()

    def set_time_style(self, style: str) -> None:
        self.time_style = style
        self.settings.set("time_style", style)
        if self.session is not None and not self._opening:
            page = QueryRecords(self.session).page(
                self.session.result, self.page_index, self.page_size, self.time_style)
            self.listener.on_page(page, self.query.text)

    def go_page(self, page: int) -> None:
        if self.session is None or self._opening:
            return
        page_obj = QueryRecords(self.session).page(
            self.session.result, page, self.page_size, self.time_style)
        self.page_index = page_obj.page
        self.listener.on_page(page_obj, self.query.text)

    def set_page_size(self, size: int) -> None:
        self.page_size = max(1, int(size))
        self.settings.set("page_size", self.page_size)
        self.page_index = 0
        if self.session is not None and not self._opening:
            page = QueryRecords(self.session).page(
                self.session.result, 0, self.page_size, self.time_style)
            self.listener.on_page(page, self.query.text)

    def select(self, index: int) -> None:
        if self.session is None or self._opening:
            return
        self.selected.add(index)
        self._detail_index = index
        generation = self._generation

        def task(report, cancelled):
            return generation, GetRecordDetail().execute(
                self.session, index, self.time_style)

        self.worker.submit("detail", task)

    def set_selection(self, indices: Iterable[int]) -> None:
        self.selected = set(int(i) for i in indices)

    def clear_selection(self) -> None:
        self.selected.clear()
        self._detail_index = None

    def export(self, scope: ExportScope, columns: Sequence[ExportColumn],
               path: str, bom: bool) -> None:
        if self.session is None or self._opening:
            return
        session = self.session
        query = self.query
        selected = sorted(self.selected)
        use_case = ExportRecords(CsvExporter(bom=bom))
        generation = self._generation

        def task(report, cancelled):
            report_obj = use_case.execute(
                session, scope, path, columns=columns, query=query,
                selected=selected, progress=report, cancelled=cancelled)
            return generation, report_obj

        self._set_busy(True, "Exporting\u2026")
        self.worker.submit("export", task)

    def cancel(self) -> None:
        self.worker.cancel_current()

    # -- message handling ---------------------------------------------
    def _handle_result(self, message: ResultMsg) -> None:
        if message.task == "open":
            generation, repo = getattr(self, "_pending_open", (-1, None))
            if generation != self._generation:
                repo.close()
                self._opening = False
                return
            old_repo = self.repository
            self.repository = repo
            self.session = message.payload[1].session
            self._opening = False
            self._pending_open = None
            if old_repo is not None:
                old_repo.close()
            self._set_busy(False)
            info = self.session.info()
            self.listener.on_opened(info, self.session.connection_rows())
            self.query = LogQuery()
            self.page_index = 0
            self._run_query()
        elif message.task == "query":
            generation, page = message.payload
            if generation != self._query_generation:
                return
            self.page_index = page.page
            self._set_busy(False)
            self.listener.on_page(page, self.query.text)
        elif message.task == "detail":
            generation, detail = message.payload
            if generation != self._generation:
                return
            self.listener.on_detail(detail)
        elif message.task == "export":
            generation, report = message.payload
            self._set_busy(False)
            if generation == self._generation:
                self.listener.on_export(report)

    def _run_query(self) -> None:
        if self.session is None or self._opening:
            return
        # Cancel a superseded query so rapid filter edits don't queue up.
        if self.worker.current_task == "query":
            self.worker.cancel_current()
        self._query_generation += 1
        generation = self._query_generation
        session = self.session
        query = self.query
        page_index = self.page_index
        page_size = self.page_size
        time_style = self.time_style

        def task(report, cancelled):
            page = QueryRecords(session).execute(
                query, page=page_index, page_size=page_size,
                time_style=time_style, cancelled=cancelled,
                progress=lambda processed, total: report(
                    "query", processed, total))
            return generation, page

        self._set_busy(True, "Searching\u2026")
        self.worker.submit("query", task)

    def _set_busy(self, busy: bool, label: str = "") -> None:
        self._busy = busy
        self.listener.on_busy(busy, label)

    def _discard_pending_open(self) -> None:
        pending = self._pending_open
        self._pending_open = None
        if pending is not None:
            _generation, repo = pending
            try:
                repo.close()
            except Exception:
                pass
