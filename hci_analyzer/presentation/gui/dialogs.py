"""Export options dialog."""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, List, Sequence

from ...application.export_records import (
    COLUMN_HEADERS,
    DEFAULT_COLUMNS,
    ExportColumn,
    ExportScope,
)

COLUMN_LABELS = {
    ExportColumn.INDEX: "序号",
    ExportColumn.FILE: "源文件",
    ExportColumn.TIME_UTC: "UTC 时间 (ISO)",
    ExportColumn.TIME_LOCAL: "本地时间",
    ExportColumn.TIME_REL_MS: "相对毫秒",
    ExportColumn.DIRECTION: "方向",
    ExportColumn.PACKET_TYPE: "HCI 包类型",
    ExportColumn.CATEGORY: "类别",
    ExportColumn.SUBTYPE: "子类型",
    ExportColumn.OPCODE: "命令 opcode",
    ExportColumn.EVENT_CODE: "事件 code",
    ExportColumn.ATT_OPCODE: "ATT opcode",
    ExportColumn.HANDLE: "连接 handle",
    ExportColumn.ATT_HANDLE: "ATT Handle",
    ExportColumn.ADDRESS: "BD_ADDR",
    ExportColumn.GATT_UUID: "GATT UUID",
    ExportColumn.ATT_VALUE_HEX: "ATT 值 hex",
    ExportColumn.L2CAP_CID: "L2CAP CID",
    ExportColumn.STATUS: "status",
    ExportColumn.LENGTH: "长度",
    ExportColumn.ORIG_LENGTH: "原始长度",
    ExportColumn.TRUNCATED: "截断",
    ExportColumn.DROPS: "丢包计数",
    ExportColumn.SUMMARY: "摘要",
    ExportColumn.DELTA_PREV_MS: "与上一条的 Δms",
    ExportColumn.DELTA_PREV_GROUP_MS: "同组上一条 Δms",
    ExportColumn.DELTA_FIRST_MS: "同组首条 Δms",
    ExportColumn.OCCURRENCE: "同组序号",
    ExportColumn.RAW_HEX: "原始 hex（体积大）",
}


class ExportDialog(tk.Toplevel):
    def __init__(
        self,
        parent,
        default_path: str,
        selected_count: int,
        default_columns: Sequence[ExportColumn],
        on_submit: Callable[[ExportScope, List[ExportColumn], str, bool], None],
    ) -> None:
        super().__init__(parent)
        try:
            bg = ttk.Style(self).lookup("App.TFrame", "background")
            if bg:
                self.configure(bg=bg)
        except tk.TclError:
            pass
        self.title("导出 CSV")
        self.resizable(False, False)
        self.transient(parent)
        self._on_submit = on_submit
        self._column_vars = {}

        self.scope_var = tk.StringVar(value=ExportScope.FILTERED.value)
        self.path_var = tk.StringVar(value=default_path)
        self.bom_var = tk.BooleanVar(value=False)

        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)

        scope_frame = ttk.LabelFrame(body, text="导出范围", padding=8)
        scope_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Radiobutton(scope_frame, text="当前筛选结果", value="filtered",
                        variable=self.scope_var).pack(side="left", padx=(0, 12))
        ttk.Radiobutton(scope_frame, text="全部记录", value="all",
                        variable=self.scope_var).pack(side="left", padx=(0, 12))
        selected_btn = ttk.Radiobutton(
            scope_frame, text="选中行 (%d)" % selected_count, value="selected",
            variable=self.scope_var)
        selected_btn.pack(side="left")
        if selected_count <= 0:
            selected_btn.state(["disabled"])

        columns_frame = ttk.LabelFrame(body, text="列", padding=8)
        columns_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        default_set = set(default_columns)
        for index, column in enumerate(ExportColumn):
            var = tk.BooleanVar(value=column in default_set)
            self._column_vars[column] = var
            ttk.Checkbutton(columns_frame, text=COLUMN_LABELS.get(column, column.value),
                            variable=var).grid(row=index // 2, column=index % 2,
                                               sticky="w", padx=(0, 18), pady=1)

        path_frame = ttk.LabelFrame(body, text="目标文件", padding=8)
        path_frame.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        entry = ttk.Entry(path_frame, textvariable=self.path_var, width=58)
        entry.grid(row=0, column=0, sticky="ew")
        ttk.Button(path_frame, text="浏览…", command=self._browse).grid(
            row=0, column=1, padx=(6, 0))
        ttk.Checkbutton(path_frame, text="UTF-8 BOM（Excel 友好）",
                        variable=self.bom_var).grid(row=1, column=0, sticky="w",
                                                    pady=(6, 0))
        path_frame.columnconfigure(0, weight=1)

        buttons = ttk.Frame(body)
        buttons.grid(row=3, column=0, sticky="e", pady=(8, 0))
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(buttons, text="开始导出", command=self._submit).pack(
            side="right", padx=(0, 8))

        self.bind("<Escape>", lambda event: self.destroy())
        self.grab_set()
        self.path_var.set(default_path)

    def _browse(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, title="导出 CSV", defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")],
            initialfile=os.path.basename(self.path_var.get()),
            initialdir=os.path.dirname(self.path_var.get()) or os.getcwd(),
        )
        if path:
            self.path_var.set(path)

    def _submit(self) -> None:
        columns = [col for col, var in self._column_vars.items() if var.get()]
        if not columns:
            messagebox.showwarning("导出", "至少选择一列", parent=self)
            return
        path = self.path_var.get().strip()
        if not path:
            messagebox.showwarning("导出", "请选择目标文件", parent=self)
            return
        if os.path.exists(path):
            if not messagebox.askyesno(
                    "覆盖确认", "文件已存在，是否覆盖？\n%s" % path, parent=self):
                return
        try:
            scope = ExportScope(self.scope_var.get())
        except ValueError:
            scope = ExportScope.FILTERED
        self.destroy()
        self._on_submit(scope, columns, path, bool(self.bom_var.get()))
