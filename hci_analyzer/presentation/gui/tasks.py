"""Single background worker + message queue for the Tk UI.

Tk is used only on the main thread.  Worker tasks receive a ``report``
callback and a cancellation predicate; they return a payload which the main
thread receives through ``queue.Queue``.
"""
from __future__ import annotations

import queue
import threading
import traceback
from typing import Any, Callable, NamedTuple, Optional, Tuple

from ...domain.errors import OperationCancelled


class ProgressMsg(NamedTuple):
    task: str
    stage: str
    processed: int
    total: int


class ResultMsg(NamedTuple):
    task: str
    payload: Any


class ErrorMsg(NamedTuple):
    task: str
    message: str
    detail: str


class CancelledMsg(NamedTuple):
    task: str


Message = object


class Worker:
    def __init__(self, messages: "queue.Queue[Message]") -> None:
        self._messages = messages
        self._tasks: "queue.Queue[Optional[Tuple[str, Callable, threading.Event]]]" = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="hci-worker", daemon=True)
        self._current_cancel: Optional[threading.Event] = None
        self._current_task: Optional[str] = None
        self._lock = threading.Lock()
        self._stopped = False

    def start(self) -> None:
        self._thread.start()

    def submit(self, task: str, fn: Callable[[Callable[[str, int, int], None],
                                             Callable[[], bool]], Any]) -> None:
        cancel = threading.Event()
        self._tasks.put((task, fn, cancel))

    @property
    def current_task(self) -> Optional[str]:
        with self._lock:
            return self._current_task

    def cancel_current(self) -> None:
        with self._lock:
            if self._current_cancel is not None:
                self._current_cancel.set()

    def shutdown(self) -> None:
        self._stopped = True
        self.cancel_current()
        self._tasks.put(None)

    # -- worker thread ------------------------------------------------
    def _run(self) -> None:
        while True:
            item = self._tasks.get()
            if item is None:
                return
            task, fn, cancel = item
            with self._lock:
                self._current_cancel = cancel
                self._current_task = task

            def report(stage: str, processed: int, total: int,
                       _task=task) -> None:
                self._messages.put(ProgressMsg(_task, stage, processed, total))

            try:
                payload = fn(report, cancel.is_set)
            except OperationCancelled:
                self._messages.put(CancelledMsg(task))
            except Exception as exc:  # noqa: BLE001 - report everything to the UI
                self._messages.put(ErrorMsg(task, str(exc), traceback.format_exc()))
            else:
                self._messages.put(ResultMsg(task, payload))
            finally:
                with self._lock:
                    self._current_cancel = None
                    self._current_task = None
