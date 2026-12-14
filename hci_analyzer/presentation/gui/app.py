"""Tk application bootstrap."""
from __future__ import annotations

import sys

from ...infrastructure.settings import SettingsStore
from .controller import AppController
from .main_window import MainWindow

_TK_HELP = """tkinter is not available in this Python interpreter.

macOS (Homebrew Python often misses the Tk binding):
  - use the system Python: /usr/bin/python3 -m hci_analyzer
  - or: brew install python-tk@3.14

No third-party Python packages are required; only the stdlib tkinter module.
"""


def run_gui(path: str = None) -> int:
    try:
        import tkinter as tk
    except ImportError as exc:
        sys.stderr.write(_TK_HELP)
        sys.stderr.write("\n%s\n" % exc)
        return 2
    try:
        root = tk.Tk()
    except Exception as exc:
        sys.stderr.write(_TK_HELP)
        sys.stderr.write("\n%s\n" % exc)
        return 2

    settings = SettingsStore()
    window = MainWindow(root, settings)
    controller = AppController(window, settings)
    window.controller = controller
    root.protocol("WM_DELETE_WINDOW", window.on_close)
    root.after(50, window._poll)
    if path:
        root.after(150, lambda: window.open_path(path))
    try:
        root.mainloop()
    except KeyboardInterrupt:
        window.on_close()
    return 0
