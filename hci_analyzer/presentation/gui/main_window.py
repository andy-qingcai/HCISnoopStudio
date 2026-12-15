"""Tkinter main window (presentation adapter).

All widget updates happen on the Tk main thread; the controller's worker
thread only posts messages that ``_poll`` drains.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, simpledialog, ttk
from typing import Dict, List, Optional

from ... import __version__
from ...application.dto import (
    CaptureInfo,
    ConnectionRow,
    ExportReport,
    PageResult,
    RecordDetail,
)
from ...application.export_records import ExportColumn, ExportScope
from ...application.timefmt import format_duration_ms, format_span
from ...domain.model.enums import Direction, PacketCategory
from ...domain.model.packet import LayerNode
from ...infrastructure.settings import SettingsStore
from . import theme as theme_mod
from .dialogs import ExportDialog
from .theme import CATEGORY_COLORS

TABLE_COLUMNS = (
    ("index", "#", 56, False),
    ("file", "文件", 116, False),
    ("time", "时间 (UTC)", 188, False),
    ("rel", "Δms", 78, False),
    ("dir", "方向", 50, False),
    ("type", "类型", 88, False),
    ("category", "类别", 148, False),
    ("summary", "摘要", 460, True),
    ("handle", "Conn", 64, False),
    ("att", "ATT", 64, False),
    ("status", "Status", 60, False),
    ("length", "长度", 60, False),
)


class MainWindow:
    def __init__(self, root: tk.Tk, settings: SettingsStore) -> None:
        self.root = root
        self.settings = settings
        self.controller = None  # set by run_gui after construction
        self._search_after = None
        self._detail_after = None
        self._last_page: Optional[PageResult] = None
        self._connection_epochs: List[Optional[int]] = [None]
        self._closing = False
        self._busy = False
        self._index_started = 0.0
        self._index_count = 0

        root.title("HCI Snoop Studio")
        self.theme = theme_mod.apply_theme(root)
        self.palette = self.theme.palette
        try:
            root.minsize(1120, 720)
        except tk.TclError:
            pass

        self.search_var = tk.StringVar()
        self.att_handle_var = tk.StringVar()
        self.uuid_var = tk.StringVar()
        self.value_regex_var = tk.StringVar()
        self.packet_regex_var = tk.StringVar()
        self.time_from_var = tk.StringVar()
        self.time_to_var = tk.StringVar()
        self._suppress_filters = False
        self.direction_var = tk.StringVar(value="全部")
        self.connection_var = tk.StringVar()
        self.errors_var = tk.BooleanVar(value=False)
        self.deep_var = tk.BooleanVar(value=False)
        self.category_vars: Dict[PacketCategory, tk.BooleanVar] = {
            cat: tk.BooleanVar(value=False) for cat in CATEGORY_COLORS
        }
        self.time_style_var = tk.StringVar(
            value=str(settings.get("time_style", "utc")))
        self.page_var = tk.StringVar(value="1")
        self.summary_var = tk.StringVar(value="打开一个 btsnoop 日志开始")
        self.status_var = tk.StringVar(value="就绪")
        self.notes_var = tk.StringVar(value="")

        self._build_menu()
        self._refresh_recent_menu()
        self._refresh_saved_menu()
        self._build_layout()
        self._bind_keys()

        geometry = settings.get("window_geometry", "1280x820")
        try:
            root.geometry(geometry)
        except tk.TclError:
            root.geometry("1280x820")

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="打开文件…", accelerator="Cmd/Ctrl+O",
                              command=self.open_dialog)
        file_menu.add_command(label="打开文件夹…", accelerator="Cmd/Ctrl+Shift+O",
                              command=self.open_folder_dialog)
        self.recent_menu = tk.Menu(file_menu, tearoff=False)
        file_menu.add_cascade(label="最近打开", menu=self.recent_menu)
        file_menu.add_separator()
        self.export_menu_index = file_menu.index("end")
        file_menu.add_command(label="导出 CSV…", accelerator="Cmd/Ctrl+E",
                              command=self.open_export_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="关闭窗口", command=self.on_close)
        menubar.add_cascade(label="文件", menu=file_menu)

        view_menu = tk.Menu(menubar, tearoff=False)
        view_menu.add_radiobutton(label="UTC 时间", value="utc",
                                  variable=self.time_style_var,
                                  command=self._set_time_style)
        view_menu.add_radiobutton(label="本地时间", value="local",
                                  variable=self.time_style_var,
                                  command=self._set_time_style)
        menubar.add_cascade(label="视图", menu=view_menu)

        query_menu = tk.Menu(menubar, tearoff=False)
        query_menu.add_command(label="查询语法 / 帮助", accelerator="F1",
                               command=self.show_query_help)
        query_menu.add_command(label="保存当前查询…",
                               command=self.save_current_query)
        self.saved_menu = tk.Menu(query_menu, tearoff=False)
        query_menu.add_cascade(label="已保存查询", menu=self.saved_menu)
        menubar.add_cascade(label="查询", menu=query_menu)

        analysis_menu = tk.Menu(menubar, tearoff=False)
        analysis_menu.add_command(label="问题摘要…", command=self.show_diagnostics)
        menubar.add_cascade(label="分析", menu=analysis_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="关于", command=self._about)
        menubar.add_cascade(label="帮助", menu=help_menu)
        self.root.config(menu=menubar)

    def _card(self, parent, padding=(12, 9)):
        p = self.palette
        outer = tk.Frame(parent, bg=p.surface, highlightbackground=p.border,
                         highlightthickness=1, bd=0)
        inner = ttk.Frame(outer, style="Card.TFrame", padding=padding)
        inner.pack(fill="both", expand=True)
        return outer, inner

    def _build_header(self) -> None:
        p = self.palette
        self.header = tk.Canvas(self.root, height=82, highlightthickness=0,
                                bd=0, bg=p.header_start)
        self.header.pack(fill="x")
        self.header.bind("<Configure>", self._draw_header)

    def _draw_header(self, event=None) -> None:
        p = self.palette
        width = max(self.header.winfo_width(), 1)
        theme_mod.header_gradient(self.header, p, width, 82)
        ui = self.theme.ui_family
        self.header.create_text(
            26, 31, text="HCI Snoop Studio", anchor="w", fill="#ffffff",
            font=(ui, 20, "bold"))
        self.header.create_text(
            26, 57, text="Android Bluetooth HCI · btsnoop 分析工作台",
            anchor="w", fill=p.header_sub, font=(ui, 10))
        if width > 760:
            self.header.create_text(
                width - 26, 40, text="离线 · 纯 Python 标准库 · DDD",
                anchor="e", fill="#e0e7ff", font=(ui, 10))

    def _build_layout(self) -> None:
        p = self.palette
        self._build_header()
        outer = ttk.Frame(self.root, style="App.TFrame", padding=(12, 10))
        outer.pack(fill="both", expand=True)

        # ---- action toolbar ------------------------------------------
        toolbar_outer, toolbar = self._card(outer, padding=(12, 9))
        toolbar_outer.pack(fill="x", pady=(0, 8))
        ttk.Button(toolbar, text="打开文件", style="Accent.TButton",
                   command=self.open_dialog).pack(side="left")
        ttk.Button(toolbar, text="打开文件夹", style="Card.TButton",
                   command=self.open_folder_dialog).pack(side="left", padx=(8, 0))
        self.export_button = ttk.Button(
            toolbar, text="导出 CSV", style="Card.TButton",
            command=self.open_export_dialog)
        self.export_button.pack(side="left", padx=(8, 12))
        self.export_button.state(["disabled"])
        ttk.Separator(toolbar, orient="vertical").pack(
            side="left", fill="y", padx=(0, 12), pady=2)
        ttk.Label(toolbar, text="搜索", style="Muted.TLabel").pack(side="left")
        self.search_entry = ttk.Entry(toolbar, textvariable=self.search_var)
        self.search_entry.pack(side="left", fill="x", expand=True, padx=(8, 10))
        ttk.Checkbutton(toolbar, text="深度搜索", variable=self.deep_var,
                        style="Card.TCheckbutton",
                        command=self._filters_changed).pack(side="left")
        ttk.Button(toolbar, text="清除", style="Ghost.TButton",
                   command=self._clear_filters).pack(side="left", padx=(6, 0))

        # ---- filters --------------------------------------------------
        filter_outer, filt = self._card(outer, padding=(12, 9))
        filter_outer.pack(fill="x", pady=(0, 8))

        row0 = ttk.Frame(filt, style="Card.TFrame")
        row0.pack(fill="x")
        ttk.Label(row0, text="筛选", style="Section.TLabel").pack(
            side="left", padx=(0, 12))
        self.category_button = ttk.Menubutton(
            row0, text="类别: 全部", style="Card.TMenubutton")
        self.category_menu = tk.Menu(self.category_button, tearoff=False)
        for category in CATEGORY_COLORS:
            self.category_menu.add_checkbutton(
                label=category.label, variable=self.category_vars[category],
                command=self._category_changed)
        self.category_button["menu"] = self.category_menu
        self.category_button.pack(side="left", padx=(0, 10))

        ttk.Label(row0, text="方向", style="Muted.TLabel").pack(side="left")
        self.direction_combo = ttk.Combobox(
            row0, textvariable=self.direction_var, width=6, state="readonly",
            values=("全部", "TX", "RX"))
        self.direction_combo.pack(side="left", padx=(6, 12))
        self.direction_combo.bind("<<ComboboxSelected>>",
                                  lambda event: self._filters_changed())

        ttk.Label(row0, text="连接", style="Muted.TLabel").pack(side="left")
        self.connection_combo = ttk.Combobox(
            row0, textvariable=self.connection_var, width=30,
            state="readonly", values=("全部连接",))
        self.connection_combo.current(0)
        self.connection_combo.pack(side="left", padx=(6, 12))
        self.connection_combo.bind("<<ComboboxSelected>>",
                                   lambda event: self._filters_changed())

        ttk.Checkbutton(row0, text="仅错误", variable=self.errors_var,
                        style="Card.TCheckbutton",
                        command=self._filters_changed).pack(side="left")

        row1 = ttk.Frame(filt, style="Card.TFrame")
        row1.pack(fill="x", pady=(8, 0))
        ttk.Label(row1, text="ATT", style="Muted.TLabel").pack(side="left")
        ttk.Entry(row1, textvariable=self.att_handle_var, width=11).pack(
            side="left", padx=(6, 10))
        ttk.Label(row1, text="UUID", style="Muted.TLabel").pack(side="left")
        ttk.Entry(row1, textvariable=self.uuid_var, width=15).pack(
            side="left", padx=(6, 10))
        ttk.Label(row1, text="值正则", style="Muted.TLabel").pack(side="left")
        ttk.Entry(row1, textvariable=self.value_regex_var, width=21).pack(
            side="left", padx=(6, 10))
        ttk.Label(row1, text="报文正则", style="Muted.TLabel").pack(side="left")
        ttk.Entry(row1, textvariable=self.packet_regex_var, width=17).pack(
            side="left", padx=(6, 10))
        preset = ttk.Menubutton(row1, text="示例", style="Card.TMenubutton")
        preset_menu = tk.Menu(preset, tearoff=False)
        preset_menu.add_command(label="HID 服务 UUID 0x1812",
                                command=lambda: self.uuid_var.set("1812"))
        preset_menu.add_command(label="HID Report UUID 0x2A4D",
                                command=lambda: self.uuid_var.set("2a4d"))
        preset_menu.add_command(label="按 ATT handle（改 0x001b）",
                                command=lambda: self.att_handle_var.set("0x001b"))
        preset_menu.add_command(label="ATT 错误",
                                command=lambda: self._apply_preset(errors=True))
        preset_menu.add_command(label="SMP / 配对",
                                command=lambda: self._apply_preset(text="cat:smp"))
        preset_menu.add_command(label="GATT 发现",
                                command=lambda: self._apply_preset(text="cat:att"))
        preset_menu.add_separator()
        preset_menu.add_command(label="清空高级条件",
                                command=self._clear_advanced)
        preset["menu"] = preset_menu
        preset.pack(side="left")
        ttk.Button(row1, text="语法 F1", style="Ghost.TButton",
                   command=self.show_query_help).pack(side="right")

        row2 = ttk.Frame(filt, style="Card.TFrame")
        row2.pack(fill="x", pady=(8, 0))
        ttk.Label(row2, text="时间范围", style="Muted.TLabel").pack(side="left")
        ttk.Label(row2, text="从", style="Muted.TLabel").pack(
            side="left", padx=(10, 4))
        ttk.Entry(row2, textvariable=self.time_from_var, width=24).pack(
            side="left")
        ttk.Label(row2, text="到", style="Muted.TLabel").pack(
            side="left", padx=(10, 4))
        ttk.Entry(row2, textvariable=self.time_to_var, width=24).pack(
            side="left")
        ttk.Label(row2, text="例: +1.5s · 1500ms · @1700000000 · ISO (UTC)",
                  style="Muted.TLabel").pack(side="left", padx=(12, 0))

        # ---- summary --------------------------------------------------
        summary_outer, summary = self._card(outer, padding=(14, 8))
        summary_outer.pack(fill="x", pady=(0, 8))
        ttk.Label(summary, textvariable=self.summary_var,
                  style="Summary.TLabel", anchor="w").pack(fill="x")

        # ---- table + detail -------------------------------------------
        self.paned = ttk.Panedwindow(outer, orient="horizontal")
        self.paned.pack(fill="both", expand=True)

        left_outer = tk.Frame(self.paned, bg=p.surface,
                              highlightbackground=p.border, highlightthickness=1)
        right_outer = tk.Frame(self.paned, bg=p.surface,
                               highlightbackground=p.border, highlightthickness=1)
        self.paned.add(left_outer, weight=3)
        self.paned.add(right_outer, weight=2)

        left = ttk.Frame(left_outer, style="Card.TFrame")
        left.pack(fill="both", expand=True)
        table_head = ttk.Frame(left, style="Card.TFrame", padding=(14, 9, 14, 4))
        table_head.pack(fill="x")
        ttk.Label(table_head, text="记录", style="CardTitle.TLabel").pack(
            side="left")

        table_frame = ttk.Frame(left, style="Card.TFrame")
        table_frame.pack(fill="both", expand=True, padx=1)
        self.tree = ttk.Treeview(
            table_frame, columns=[c[0] for c in TABLE_COLUMNS],
            show="headings", selectmode="extended")
        anchors = {
            "index": "center", "file": "w", "time": "w", "rel": "e",
            "dir": "center", "type": "center", "category": "w",
            "summary": "w", "handle": "center", "att": "center",
            "status": "center", "length": "e",
        }
        for key, title, width, stretch in TABLE_COLUMNS:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=max(40, width // 2),
                             stretch=stretch, anchor=anchors.get(key, "w"))
        yscroll = ttk.Scrollbar(table_frame, orient="vertical",
                                command=self.tree.yview)
        xscroll = ttk.Scrollbar(table_frame, orient="horizontal",
                                command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set,
                            xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        theme_mod.configure_treeview_tags(self.tree, p)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Prior>", lambda event: self._page_delta(-1))
        self.tree.bind("<Next>", lambda event: self._page_delta(1))

        pager = ttk.Frame(left, style="Card.TFrame", padding=(10, 8))
        pager.pack(fill="x")
        ttk.Separator(pager, orient="horizontal").pack(fill="x", pady=(0, 6))
        pager_row = ttk.Frame(pager, style="Card.TFrame")
        pager_row.pack(fill="x")
        ttk.Button(pager_row, text="|<", width=3, style="Pager.TButton",
                   command=lambda: self._goto_page(0)).pack(side="left")
        ttk.Button(pager_row, text="<", width=3, style="Pager.TButton",
                   command=lambda: self._page_delta(-1)).pack(side="left", padx=2)
        ttk.Button(pager_row, text=">", width=3, style="Pager.TButton",
                   command=lambda: self._page_delta(1)).pack(side="left", padx=2)
        ttk.Button(pager_row, text=">|", width=3, style="Pager.TButton",
                   command=self._goto_last).pack(side="left")
        self.page_entry = ttk.Entry(pager_row, textvariable=self.page_var, width=6)
        self.page_entry.pack(side="left", padx=(10, 4))
        self.page_entry.bind("<Return>", self._jump_page)
        self.page_label = ttk.Label(pager_row, text="第 - / - 页",
                                    style="Muted.TLabel")
        self.page_label.pack(side="left", padx=(2, 8))
        ttk.Label(pager_row, text="每页", style="Muted.TLabel").pack(side="left")
        self.page_size_combo = ttk.Combobox(
            pager_row, values=("500", "1000", "2000", "5000"), width=6,
            state="readonly")
        self.page_size_combo.set(str(self.settings.get("page_size", 1000)))
        self.page_size_combo.pack(side="left", padx=(4, 2))
        self.page_size_combo.bind("<<ComboboxSelected>>", self._page_size_changed)
        self.hit_label = ttk.Label(pager_row, text="", style="Muted.TLabel")
        self.hit_label.pack(side="right")

        self._build_detail(right_outer)

        # ---- status bar ----------------------------------------------
        status_outer, status = self._card(outer, padding=(12, 7))
        status_outer.pack(fill="x", pady=(8, 0))
        self.progress = ttk.Progressbar(status, mode="indeterminate", length=170)
        self.cancel_button = ttk.Button(status, text="取消", style="Card.TButton",
                                        command=self._cancel)
        self.status_label = ttk.Label(status, textvariable=self.status_var,
                                      style="Status.TLabel", anchor="w")
        self.status_label.pack(side="left", fill="x", expand=True)

        self.root.after(120, self._set_initial_sash)

    def _build_detail(self, parent) -> None:
        p = self.palette
        inner = ttk.Frame(parent, style="Card.TFrame")
        inner.pack(fill="both", expand=True)
        header = ttk.Frame(inner, style="Card.TFrame", padding=(14, 10, 14, 4))
        header.pack(fill="x")
        ttk.Label(header, textvariable=self.notes_var, anchor="w",
                  style="Muted.TLabel").pack(fill="x")
        notebook = ttk.Notebook(inner)
        notebook.pack(fill="both", expand=True, padx=10, pady=(6, 10))

        decode_frame = ttk.Frame(notebook, style="Card.TFrame")
        hex_frame = ttk.Frame(notebook, style="Card.TFrame")
        notebook.add(decode_frame, text="解码")
        notebook.add(hex_frame, text="Hex")

        self.detail_tree = ttk.Treeview(
            decode_frame, columns=("value",), show="tree headings",
            selectmode="browse")
        self.detail_tree.heading("#0", text="层 / 字段")
        self.detail_tree.heading("value", text="值")
        self.detail_tree.column("#0", width=210, minwidth=120, stretch=False)
        self.detail_tree.column("value", width=430, minwidth=180, stretch=True)
        self.detail_tree.tag_configure(
            "layer", font=(self.theme.ui_family, 10, "bold"),
            foreground=p.accent)
        dscroll = ttk.Scrollbar(decode_frame, orient="vertical",
                                command=self.detail_tree.yview)
        self.detail_tree.configure(yscrollcommand=dscroll.set)
        self.detail_tree.pack(side="left", fill="both", expand=True)
        dscroll.pack(side="right", fill="y")

        mono = self._mono_font()
        self.hex_text = tk.Text(
            hex_frame, wrap="none", font=mono, state="disabled",
            width=60, height=20, bg=p.hex_bg, fg=p.hex_fg,
            insertbackground="#ffffff", selectbackground=p.accent,
            selectforeground="#ffffff", relief="flat", bd=0,
            padx=12, pady=10, highlightthickness=0)
        hscroll = ttk.Scrollbar(hex_frame, orient="horizontal",
                                command=self.hex_text.xview)
        vscroll = ttk.Scrollbar(hex_frame, orient="vertical",
                                command=self.hex_text.yview)
        self.hex_text.configure(xscrollcommand=hscroll.set,
                                yscrollcommand=vscroll.set)
        self.hex_text.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll.grid(row=1, column=0, sticky="ew")
        hex_frame.rowconfigure(0, weight=1)
        hex_frame.columnconfigure(0, weight=1)

    def _mono_font(self):
        return (self.theme.mono_family, 10)

    def _set_initial_sash(self) -> None:
        try:
            width = max(self.paned.winfo_width(), 900)
            self.paned.sashpos(0, int(width * 0.62))
        except tk.TclError:
            pass

    def _bind_keys(self) -> None:
        self.root.bind("<Command-o>", lambda e: self.open_dialog())
        self.root.bind("<Control-o>", lambda e: self.open_dialog())
        self.root.bind("<Command-Shift-O>", lambda e: self.open_folder_dialog())
        self.root.bind("<Control-Shift-O>", lambda e: self.open_folder_dialog())
        self.root.bind("<Command-f>", lambda e: self.search_entry.focus_set())
        self.root.bind("<Control-f>", lambda e: self.search_entry.focus_set())
        self.root.bind("<Command-e>", lambda e: self.open_export_dialog())
        self.root.bind("<Control-e>", lambda e: self.open_export_dialog())
        self.root.bind("<Escape>", lambda e: self._cancel())
        self.root.bind("<F1>", lambda e: self.show_query_help())
        self.search_var.trace_add("write", self._search_changed)
        for var in (self.att_handle_var, self.uuid_var,
                    self.value_regex_var, self.packet_regex_var,
                    self.time_from_var, self.time_to_var):
            var.trace_add("write", self._search_changed)

    # ------------------------------------------------------------------
    # controller listener
    # ------------------------------------------------------------------
    def on_busy(self, busy: bool, label: str = "") -> None:
        self._busy = busy
        if busy:
            self.status_var.set(label or "处理中…")
            if label.startswith("Indexing"):
                self._index_started = time.monotonic()
                self._index_count = 0
                self.progress.configure(mode="indeterminate")
                self.progress.start(15)
            if not self.cancel_button.winfo_ismapped():
                self.cancel_button.pack(side="right", padx=(8, 0))
            if not self.progress.winfo_ismapped():
                self.progress.pack(side="right", padx=(8, 0))
            self.export_button.state(["disabled"])
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)
            if self.progress.winfo_ismapped():
                self.progress.pack_forget()
            if self.cancel_button.winfo_ismapped():
                self.cancel_button.pack_forget()
            if self.controller is not None and self.controller.session is not None:
                self.export_button.state(["!disabled"])

    def on_progress(self, stage: str, processed: int, total: int) -> None:
        if total > 0:
            if str(self.progress.cget("mode")) != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.configure(maximum=total, value=min(processed, total))
            if stage == "index":
                self._index_count = processed
                percent = 100.0 * min(processed, total) / total
                rate = (processed / max(0.001, time.monotonic()
                                        - self._index_started)
                        if self._index_started else 0)
                eta = ((total - processed) / rate) if rate > 0 else 0
                self.status_var.set(
                    "索引中 %.0f%% · %s / %s 条 · ETA %s" % (
                        percent, "{:,}".format(processed),
                        "{:,}".format(total), format_span(int(eta * 1e9))))
            else:
                self.status_var.set("%s: %s / %s" % (
                    "搜索" if stage == "query" else "导出",
                    "{:,}".format(processed), "{:,}".format(total)))
        elif stage == "index":
            self._index_count = processed
            if self._index_started:
                elapsed = max(0.001, time.monotonic() - self._index_started)
                rate = processed / elapsed
                if processed:
                    self.status_var.set("索引中… %s 条 (%.0f 条/s)" % (
                        "{:,}".format(processed), rate))
                else:
                    self.status_var.set("索引中…")

    def on_opened(self, info: CaptureInfo, connections: List[ConnectionRow]) -> None:
        name = os.path.basename(info.path)
        self.root.title("%s — HCI Snoop Studio" % name)
        stats = info.stats
        error_text = "错误 %d" % stats.error_count
        if stats.top_errors:
            error_text += "（%s ×%d）" % (stats.top_errors[0][0],
                                          stats.top_errors[0][1])
        trunc_text = (" · 截断 %d" % stats.truncated_records
                      if stats.truncated_records else "")
        self.summary_var.set(
            "%s · %s 条记录 · 跨度 %s · %s%s · 连接 %d · %s" % (
                name, "{:,}".format(info.record_count),
                format_span(stats.duration_ns), error_text, trunc_text,
                stats.connection_count, info.header.datalink_label))
        notes = " · ".join(info.notes)
        if len(notes) > 700:
            notes = notes[:700] + " …"
        self.notes_var.set(notes)
        self._reset_filter_controls()
        self.connection_combo["values"] = tuple(
            ["全部连接"] + [
                "%s %s  #%s-%s" % (row.handle, row.address,
                                    row.start_index, row.end_index)
                for row in connections
            ])
        self._connection_epochs = [None] + [row.epoch_id for row in connections]
        self.connection_combo.current(0)
        self._clear_table()
        self._clear_detail()
        self.export_button.state(["!disabled"])
        self.status_var.set("索引完成：%s" % format_duration_ms(info.elapsed_ms))

    def on_page(self, page: PageResult, query_text: str) -> None:
        self._last_page = page
        self._clear_table()
        tree = self.tree
        for row in page.rows:
            tags = ["cat_%d" % int(row.category)]
            if row.truncated:
                tags.append("truncated")
            if row.status not in ("", "-") and row.status != "0":
                tags.append("error")
            tree.insert("", "end", iid=str(row.index), values=row.as_values(),
                        tags=tuple(tags))
        total = page.total
        page_no = page.page + 1
        page_count = page.page_count
        self.page_label.configure(text="第 %d / %d 页" % (page_no, page_count))
        self.page_var.set(str(page_no))
        self.hit_label.configure(text="命中 %s 条 · %s" % (
            "{:,}".format(total), format_duration_ms(page.elapsed_ms)))
        if total:
            start = page.page * page.page_size + 1
            end = start + len(page.rows) - 1
            self.status_var.set("显示 %d–%d / %s 条%s" % (
                start, end, "{:,}".format(total),
                "（查询已取消，结果不完整）" if page.cancelled else ""))
        else:
            self.status_var.set("没有匹配的记录" if query_text.strip()
                                else "日志为空")
        self._clear_detail()

    def on_detail(self, detail: RecordDetail) -> None:
        notes = [detail.time_text, detail.direction,
                 "type=%d" % detail.packet_type, detail.summary]
        if detail.fragment_text:
            notes.append("分片 " + detail.fragment_text)
        if detail.notes:
            notes.extend(detail.notes)
        self.notes_var.set(" · ".join(notes))
        self._clear_detail_tree()
        for layer in detail.decoded.layers:
            self._insert_layer("", layer)
        self.hex_text.configure(state="normal")
        self.hex_text.delete("1.0", "end")
        self.hex_text.insert("1.0", detail.hex_dump)
        self.hex_text.configure(state="disabled")
        self.status_var.set("记录 #%d：%s" % (detail.index, detail.summary))

    def on_export(self, report: ExportReport) -> None:
        if report.cancelled:
            self.status_var.set("导出已取消，未生成文件")
            messagebox.showwarning("导出", "导出已取消，未生成文件。",
                                   parent=self.root)
            return
        self.status_var.set("已导出 %d 行到 %s" % (report.rows, report.path))
        messagebox.showinfo(
            "导出完成",
            "已写入 %d 行\n%s\n%d 字节\n耗时 %s" % (
                report.rows, report.path, report.bytes_written,
                format_duration_ms(report.elapsed_ms)),
            parent=self.root)

    def on_error(self, stage: str, message: str) -> None:
        self.status_var.set("%s 失败：%s" % (stage, message))
        if stage in ("open", "export"):
            messagebox.showerror("错误", message, parent=self.root)
        elif stage == "query":
            self.search_entry.configure(foreground=self.palette.danger)
            self.status_var.set("查询语法错误：%s" % message)
        else:
            self.status_var.set("%s 失败：%s" % (stage, message))

    def on_cancelled(self, stage: str) -> None:
        self.status_var.set("%s 已取消" % stage)

    def on_status(self, text: str) -> None:
        self.status_var.set(text)

    # ------------------------------------------------------------------
    # actions
    # ------------------------------------------------------------------
    def open_dialog(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root, title="打开 btsnoop 日志",
            initialdir=str(self.settings.get("last_dir", os.path.expanduser("~"))),
            filetypes=[
                ("Bluetooth HCI logs", "*.log *.btsnoop *.last *.txt"),
                ("All files", "*.*"),
            ])
        if path:
            self.open_path(path)

    def open_folder_dialog(self) -> None:
        path = filedialog.askdirectory(
            parent=self.root, title="打开 HCI 日志文件夹",
            initialdir=str(self.settings.get("last_dir", os.path.expanduser("~"))))
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        absolute = os.path.abspath(path)
        self.settings.set("last_dir", absolute if os.path.isdir(absolute)
                          else os.path.dirname(absolute))
        recent = [absolute] + [p for p in self.settings.get("recent_files", [])
                               if p != absolute]
        self.settings.set("recent_files", recent[:10])
        self.settings.set("last_path", absolute)
        self.settings.save()
        self._refresh_recent_menu()
        self.notes_var.set("")
        if self.controller is not None:
            self.controller.open_path(path)

    def open_export_dialog(self) -> None:
        if self.controller is None or self.controller.session is None:
            return
        selected_count = len(self.tree.selection())
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        default_path = os.path.join(
            str(self.settings.get("last_dir", os.path.expanduser("~"))),
            "btsnoop_export_%s.csv" % stamp)
        columns = []
        for key in self.settings.get("csv_columns", []):
            try:
                columns.append(ExportColumn(key))
            except ValueError:
                continue
        if not columns:
            columns = [ExportColumn.INDEX, ExportColumn.TIME_UTC,
                       ExportColumn.DIRECTION, ExportColumn.CATEGORY,
                       ExportColumn.SUBTYPE, ExportColumn.SUMMARY]
        ExportDialog(self.root, default_path, selected_count, columns,
                     self._start_export)

    def _start_export(self, scope: ExportScope, columns, path: str,
                      bom: bool) -> None:
        self.settings.set("csv_columns", [col.value for col in columns])
        self.settings.save()
        if self.controller is not None:
            self.controller.export(scope, columns, path, bom)

    def _set_time_style(self) -> None:
        if self.controller is not None:
            self.controller.set_time_style(self.time_style_var.get())

    def _refresh_recent_menu(self) -> None:
        menu = getattr(self, "recent_menu", None)
        if menu is None:
            return
        menu.delete(0, "end")
        recent = list(self.settings.get("recent_files", []))
        if not recent:
            menu.add_command(label="(空)", state="disabled")
            return
        for path in recent:
            label = os.path.basename(path.rstrip("/")) or path
            menu.add_command(label=label, command=lambda p=path: self.open_path(p))

    def _refresh_saved_menu(self) -> None:
        menu = getattr(self, "saved_menu", None)
        if menu is None:
            return
        menu.delete(0, "end")
        saved = self.settings.get("saved_queries", {})
        if not isinstance(saved, dict) or not saved:
            menu.add_command(label="(空)", state="disabled")
            return
        for name in sorted(saved):
            menu.add_command(label=name,
                             command=lambda n=name: self.load_saved_query(n))

    def _filter_state(self) -> dict:
        return {
            "search": self.search_var.get(),
            "att_handle": self.att_handle_var.get(),
            "uuid": self.uuid_var.get(),
            "value": self.value_regex_var.get(),
            "packet": self.packet_regex_var.get(),
            "time_from": self.time_from_var.get(),
            "time_to": self.time_to_var.get(),
            "categories": [cat.name for cat, var in self.category_vars.items()
                           if var.get()],
            "direction": self.direction_var.get(),
            "errors": bool(self.errors_var.get()),
            "deep": bool(self.deep_var.get()),
        }

    def _apply_filter_state(self, state: dict) -> None:
        self._suppress_filters = True
        self.search_var.set(str(state.get("search", "")))
        self.att_handle_var.set(str(state.get("att_handle", "")))
        self.uuid_var.set(str(state.get("uuid", "")))
        self.value_regex_var.set(str(state.get("value", "")))
        self.packet_regex_var.set(str(state.get("packet", "")))
        self.time_from_var.set(str(state.get("time_from", "")))
        self.time_to_var.set(str(state.get("time_to", "")))
        wanted = set(state.get("categories", []))
        for cat, var in self.category_vars.items():
            var.set(cat.name in wanted)
        self.direction_var.set(str(state.get("direction", "全部")))
        self.errors_var.set(bool(state.get("errors", False)))
        self.deep_var.set(bool(state.get("deep", False)))
        selected = sum(1 for var in self.category_vars.values() if var.get())
        self.category_button.configure(
            text="类别: 全部" if not selected else "类别: %d/%d" % (
                selected, len(self.category_vars)))
        self._suppress_filters = False
        self._filters_changed()

    def save_current_query(self) -> None:
        if self.controller is None or self.controller.session is None:
            return
        name = simpledialog.askstring("保存查询", "名称：", parent=self.root)
        if not name:
            return
        saved = self.settings.get("saved_queries", {})
        if not isinstance(saved, dict):
            saved = {}
        saved[name.strip()] = self._filter_state()
        self.settings.set("saved_queries", saved)
        self.settings.save()
        self._refresh_saved_menu()
        self.status_var.set("已保存查询：%s" % name.strip())

    def load_saved_query(self, name: str) -> None:
        saved = self.settings.get("saved_queries", {})
        state = saved.get(name) if isinstance(saved, dict) else None
        if isinstance(state, dict):
            self._apply_filter_state(state)

    def _apply_preset(self, text: str = "", errors: bool = False,
                      uuid: str = "", att_handle: str = "") -> None:
        self._suppress_filters = True
        if text:
            self.search_var.set(text)
        if uuid:
            self.uuid_var.set(uuid)
        if att_handle:
            self.att_handle_var.set(att_handle)
        if errors:
            self.errors_var.set(True)
        self._suppress_filters = False
        self._filters_changed()

    def show_diagnostics(self) -> None:
        if self.controller is None or self.controller.session is None:
            return
        stats = self.controller.session.capture.statistics
        p = self.palette
        win = tk.Toplevel(self.root)
        win.title("问题摘要")
        win.transient(self.root)
        win.configure(bg=p.bg)
        ttk.Label(win, text="总计 %d 条 · 错误 %d · 截断 %d" % (
            stats.record_count, stats.error_count,
            stats.truncated_records), anchor="w").pack(
                fill="x", padx=12, pady=(10, 6))
        frame = ttk.Frame(win)
        frame.pack(fill="both", expand=True, padx=12)
        listbox = tk.Listbox(
            frame, width=72, height=12, bg=p.surface, fg=p.text,
            selectbackground=p.accent, selectforeground="#ffffff",
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=p.border, highlightcolor=p.accent,
            font=(self.theme.ui_family, 11))
        listbox.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=listbox.yview)
        scroll.pack(side="right", fill="y")
        listbox.configure(yscrollcommand=scroll.set)
        codes = []
        for label, count in stats.top_errors:
            listbox.insert("end", "%s  × %d" % (label, count))
            match = re.match(r"0x([0-9A-Fa-f]{2})", label)
            codes.append(int(match.group(1), 16) if match else None)
        if not codes:
            listbox.insert("end", "没有非零 status 的记录")

        def use_selected(event=None):
            selection = listbox.curselection()
            if not selection:
                return
            code = codes[selection[0]]
            if code is None:
                return
            self.search_var.set("status:0x%02X" % code)
            win.destroy()

        listbox.bind("<Double-Button-1>", use_selected)
        buttons = ttk.Frame(win)
        buttons.pack(fill="x", padx=10, pady=8)
        if stats.truncated_records:
            ttk.Button(buttons, text="只看截断记录",
                       command=lambda: (self.search_var.set("truncated:true"),
                                        win.destroy())).pack(side="left")
        ttk.Button(buttons, text="关闭", command=win.destroy).pack(side="right")
        ttk.Label(buttons, text="双击错误项按 status 过滤",
                  style="Muted.TLabel").pack(side="left", padx=8)
        win.grab_set()

    def show_query_help(self) -> None:
        text = (
            "查询语法（AND 连接，支持 /正则/ims）\n\n"
            "连接/时间\n"
            "  handle:0x40            HCI 连接 handle\n"
            "  epoch:3                连接 epoch（GUI 连接下拉）\n"
            "  since:+1.5s until:+3s  相对首条；ms/s/m/h\n"
            "  since:@1700000000      绝对 Unix 秒\n"
            "  since:2026-12-15T10:00:00Z   绝对 ISO\n\n"
            "ATT / GATT\n"
            "  att_handle:0x0014      ATT 属性 handle\n"
            "  att_handle:0x10-0x1f   范围\n"
            "  att_opcode:0x1b        通知（也可 att:0x1b）\n"
            "  uuid:2a4d              GATT UUID（16/32/128-bit）\n"
            "  uuid:/2a4/             UUID 正则\n"
            "  value:/temp=3\\d/i     ATT value 正则（hex/ASCII）\n"
            "  regex:/1B12/           整条报文正则\n\n"
            "其他\n"
            "  cat:att,smp  dir:tx  status!=0  len:>=16  deep\n"
            "  \"write request\"      带空格短语\n\n"
            "示例：handle:0x40 att_handle:0x0014 att_opcode:0x1b\n"
            "      uuid:1812 value:/0100/\n"
        )
        p = self.palette
        win = tk.Toplevel(self.root)
        win.title("查询语法")
        win.transient(self.root)
        win.configure(bg=p.bg)
        box = tk.Text(win, width=78, height=28, wrap="none",
                      font=self._mono_font(), bg=p.hex_bg, fg=p.hex_fg,
                      insertbackground="#ffffff", relief="flat", bd=0,
                      padx=14, pady=12, highlightthickness=0,
                      selectbackground=p.accent, selectforeground="#ffffff")
        box.insert("1.0", text)
        box.configure(state="disabled")
        box.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        ttk.Button(win, text="关闭", command=win.destroy).pack(pady=8)
        win.grab_set()

    def _about(self) -> None:
        messagebox.showinfo(
            "关于 HCI Snoop Studio",
            "HCI Snoop Studio %s\n\n纯 Python 标准库的 Android btsnoop 分析器。\n"
            "DDD 分层 · 浅解码索引 · 按需深解码 · 目录归并 · G 级磁盘索引 · CSV 流式导出"
            % __version__,
            parent=self.root)

    # ------------------------------------------------------------------
    # filters / paging
    # ------------------------------------------------------------------
    def _search_changed(self, *args) -> None:
        if self._suppress_filters:
            return
        self.search_entry.configure(foreground="")
        if self._search_after is not None:
            self.root.after_cancel(self._search_after)
        self._search_after = self.root.after(250, self._filters_changed)

    def _filters_changed(self) -> None:
        self._search_after = None
        if self._suppress_filters:
            return
        if self.controller is None or self.controller.session is None:
            return
        categories = [cat for cat, var in self.category_vars.items()
                      if var.get()]
        direction = None
        label = self.direction_var.get()
        if label == "TX":
            direction = Direction.HOST_TO_CONTROLLER
        elif label == "RX":
            direction = Direction.CONTROLLER_TO_HOST
        index = self.connection_combo.current()
        epoch_id = None
        if 0 <= index < len(self._connection_epochs):
            epoch_id = self._connection_epochs[index]
        self.controller.apply_filters(
            self.search_var.get(), categories, direction, epoch_id,
            self.errors_var.get(), self.deep_var.get(),
            self.att_handle_var.get(), self.uuid_var.get(),
            self.value_regex_var.get(), self.packet_regex_var.get(),
            self.time_from_var.get(), self.time_to_var.get())

    def _category_changed(self) -> None:
        selected = sum(1 for var in self.category_vars.values() if var.get())
        total = len(self.category_vars)
        self.category_button.configure(
            text="类别: 全部" if selected == 0 else "类别: %d/%d" % (selected, total))
        self._filters_changed()

    def _clear_advanced(self) -> None:
        self.att_handle_var.set("")
        self.uuid_var.set("")
        self.value_regex_var.set("")
        self.packet_regex_var.set("")
        self.time_from_var.set("")
        self.time_to_var.set("")

    def _reset_filter_controls(self) -> None:
        self._suppress_filters = True
        for var in self.category_vars.values():
            var.set(False)
        self.category_button.configure(text="类别: 全部")
        self.direction_var.set("全部")
        self.connection_combo.current(0)
        self.errors_var.set(False)
        self.deep_var.set(False)
        self.search_var.set("")
        self._clear_advanced()
        self._suppress_filters = False

    def _clear_filters(self) -> None:
        self._reset_filter_controls()
        self._filters_changed()

    def _page_delta(self, delta: int) -> None:
        if self._last_page is None:
            return
        self._goto_page(self._last_page.page + delta)

    def _goto_page(self, page: int) -> None:
        if self.controller is not None:
            self.controller.go_page(page)

    def _goto_last(self) -> None:
        if self._last_page is not None:
            self._goto_page(self._last_page.page_count - 1)

    def _jump_page(self, event=None) -> None:
        try:
            page = int(self.page_var.get()) - 1
        except ValueError:
            return
        self._goto_page(page)

    def _page_size_changed(self, event=None) -> None:
        try:
            size = int(self.page_size_combo.get())
        except ValueError:
            return
        if self.controller is not None:
            self.controller.set_page_size(size)

    # ------------------------------------------------------------------
    # selection / detail
    # ------------------------------------------------------------------
    def _on_tree_select(self, event=None) -> None:
        selection = self.tree.selection()
        if self.controller is not None:
            self.controller.set_selection(int(iid) for iid in selection)
        if not selection:
            return
        index = int(selection[-1])
        if self._detail_after is not None:
            self.root.after_cancel(self._detail_after)
        self._detail_after = self.root.after(
            120, lambda: self.controller.select(index) if self.controller else None)

    def _clear_table(self) -> None:
        children = self.tree.get_children()
        for start in range(0, len(children), 1000):
            self.tree.delete(*children[start:start + 1000])

    def _clear_detail(self) -> None:
        self.notes_var.set("")
        self._clear_detail_tree()
        self.hex_text.configure(state="normal")
        self.hex_text.delete("1.0", "end")
        self.hex_text.configure(state="disabled")

    def _clear_detail_tree(self) -> None:
        children = self.detail_tree.get_children()
        if children:
            self.detail_tree.delete(*children)

    def _insert_layer(self, parent: str, node: LayerNode) -> None:
        iid = self.detail_tree.insert(parent, "end", text=node.name, open=True,
                                      tags=("layer",))
        for key, value in node.fields:
            self.detail_tree.insert(iid, "end", text=key, values=(value,))
        for child in node.children:
            self._insert_layer(iid, child)

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def _poll(self) -> None:
        if self._closing:
            return
        if self.controller is not None:
            self.controller.poll()
        self.root.after(50, self._poll)

    def _cancel(self) -> None:
        if self._busy and self.controller is not None:
            self.controller.cancel()
            self.status_var.set("正在取消…")

    def on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.settings.set("window_geometry", self.root.geometry())
            self.settings.set("page_size", int(self.page_size_combo.get()))
            self.settings.save()
        except Exception:
            pass
        if self.controller is not None:
            self.controller.close()
        self.root.destroy()
