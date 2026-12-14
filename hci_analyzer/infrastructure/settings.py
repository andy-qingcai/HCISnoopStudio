"""Small JSON settings store (recent directory, page size, column choices).

Kept deliberately dumb: settings must never prevent the app from starting.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict

_APP_DIR = os.path.join(os.path.expanduser("~"), ".hci_snoop_studio")
_DEFAULT_PATH = os.path.join(_APP_DIR, "settings.json")

_DEFAULTS: Dict[str, Any] = {
    "last_dir": os.path.expanduser("~"),
    "page_size": 1000,
    "time_style": "utc",
    "csv_bom": False,
    "csv_columns": [
        "file", "index", "time_utc", "direction", "packet_type", "category",
        "subtype", "handle", "att_handle", "status", "length", "summary",
        "delta_prev_group_ms",
    ],
    "window_geometry": "1280x820",
    "recent_files": [],
    "last_path": "",
    "saved_queries": {},
}


class SettingsStore:
    def __init__(self, path: str = _DEFAULT_PATH) -> None:
        self.path = path
        self._data = dict(_DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                stored = json.load(handle)
            if isinstance(stored, dict):
                for key, value in stored.items():
                    if key in _DEFAULTS:
                        self._data[key] = value
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self._data, handle, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
