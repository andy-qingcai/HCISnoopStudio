"""Headless-ish GUI smoke test: opens the demo, queries, selects a row, closes.

Requires a Python with tkinter and a desktop session:
    /usr/bin/python3 tools/gui_smoke.py
"""
from __future__ import annotations

import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hci_analyzer.infrastructure.settings import SettingsStore  # noqa: E402
from hci_analyzer.presentation.gui.controller import AppController  # noqa: E402
from hci_analyzer.presentation.gui.main_window import MainWindow  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "samples", "demo.btsnoop")


def main() -> int:
    if not os.path.exists(DEMO):
        print("missing %s; run tools/make_samples.py" % DEMO)
        return 2
    root = tk.Tk()
    settings = SettingsStore("/tmp/hci_gui_smoke_settings.json")
    window = MainWindow(root, settings)
    controller = AppController(window, settings)
    window.controller = controller
    state = {"opened": False, "query": False, "advanced": False, "detail": False}

    def opened():
        assert controller.session is not None
        assert len(window.tree.get_children()) > 0
        state["opened"] = True
        controller.apply_filters("att", [], None, None, False, False)

    def queried():
        rows = window.tree.get_children()
        assert rows, "ATT query returned no rows"
        state["query"] = True
        # Advanced filter field: HID report value handle 0x0014.
        window.att_handle_var.set("0x0014")

    def advanced():
        rows = window.tree.get_children()
        assert len(rows) == 4, "expected 4 HID report notifications, got %d" % len(rows)
        state["advanced"] = True
        window.tree.selection_set(rows[0])
        window.tree.event_generate("<<TreeviewSelect>>")

    def detailed():
        assert window.detail_tree.get_children(), "detail tree is empty"
        state["detail"] = True
        window.on_close()

    root.after(60, lambda: window.open_path(DEMO))
    root.after(700, opened)
    root.after(1200, queried)
    root.after(2000, advanced)
    root.after(2600, detailed)
    root.after(3300, window.on_close)
    root.after(50, window._poll)
    root.mainloop()
    if all(state.values()):
        print("GUI smoke OK: open, query, advanced att_handle filter, detail")
        return 0
    print("GUI smoke failed:", state)
    return 1


if __name__ == "__main__":
    sys.exit(main())
