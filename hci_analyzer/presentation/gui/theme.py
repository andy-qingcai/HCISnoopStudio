"""Visual design system for the tkinter UI (pure stdlib ttk/Canvas).

A single light theme ("Aurora") with:
* indigo/blue accent + soft slate surfaces
* card-based layout with subtle borders
* consistent ttk styles for buttons, entries, combos, treeviews, tabs, scrollbars
* a gradient header canvas and a dark hex terminal panel

Works with Tk 8.5 (macOS system Python) and Tk 9.x.
"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont, ttk
from typing import Dict

from ...domain.model.enums import PacketCategory


@dataclass(frozen=True)
class Palette:
    bg: str = "#f3f5fa"
    surface: str = "#ffffff"
    surface_alt: str = "#eef2f8"
    border: str = "#dfe5ef"
    text: str = "#1e293b"
    muted: str = "#64748b"
    accent: str = "#4f46e5"
    accent_hover: str = "#4338ca"
    accent_soft: str = "#eef2ff"
    accent_text: str = "#ffffff"
    header_start: str = "#0f172a"
    header_end: str = "#312e81"
    header_sub: str = "#c7d2fe"
    danger: str = "#b91c1c"
    warning_bg: str = "#fff7d6"
    select_bg: str = "#4f46e5"
    select_fg: str = "#ffffff"
    hex_bg: str = "#0f172a"
    hex_fg: str = "#dbe4f0"
    hex_muted: str = "#64748b"


LIGHT = Palette()

CATEGORY_COLORS: Dict[PacketCategory, str] = {
    PacketCategory.COMMAND: "#eef2ff",
    PacketCategory.EVENT: "#ecfdf5",
    PacketCategory.ACL_ATT: "#fff7ed",
    PacketCategory.ACL_SMP: "#f5f3ff",
    PacketCategory.ACL_L2CAP_SIGNALING: "#ecfeff",
    PacketCategory.ACL_RFCOMM: "#fdf2f8",
    PacketCategory.ACL_SDP: "#f0fdf4",
    PacketCategory.ACL_OTHER: "#f8fafc",
    PacketCategory.SCO: "#f1f5f9",
    PacketCategory.ISO: "#f5f3ff",
    PacketCategory.VENDOR: "#fffbeb",
    PacketCategory.UNKNOWN: "#fef2f2",
}


@dataclass(frozen=True)
class Theme:
    palette: Palette
    ui_family: str
    mono_family: str
    ui_size: int = 11


def _pick_family(root: tk.Misc, candidates) -> str:
    try:
        available = set(tkfont.families())
    except tk.TclError:
        return "TkDefaultFont"
    for name in candidates:
        if name in available:
            return name
    return "TkDefaultFont"


def _mix(c1: str, c2: str, t: float) -> str:
    def channel(color: str, index: int) -> int:
        value = color.lstrip("#")
        return int(value[index:index + 2], 16)

    r = int(channel(c1, 0) + (channel(c2, 0) - channel(c1, 0)) * t)
    g = int(channel(c1, 2) + (channel(c2, 2) - channel(c1, 2)) * t)
    b = int(channel(c1, 4) + (channel(c2, 4) - channel(c1, 4)) * t)
    return "#%02x%02x%02x" % (r, g, b)


def apply_theme(root: tk.Misc, palette: Palette = LIGHT) -> Theme:
    ui_family = _pick_family(
        root, ("SF Pro Text", "SF Pro Display", "Helvetica Neue",
               "Segoe UI", "Inter", "Arial", "TkDefaultFont"))
    mono_family = _pick_family(
        root, ("SF Mono", "Menlo", "Consolas", "DejaVu Sans Mono",
               "Courier New", "TkFixedFont"))
    theme = Theme(palette=palette, ui_family=ui_family, mono_family=mono_family)

    root.configure(bg=palette.bg)
    try:
        root.option_add("*Menu.background", palette.surface)
        root.option_add("*Menu.foreground", palette.text)
        root.option_add("*Menu.activeBackground", palette.accent_soft)
        root.option_add("*Menu.activeForeground", palette.text)
        root.option_add("*Menu.selectColor", palette.accent)
        root.option_add("*Menu.font", (ui_family, 11))
        root.option_add("*TCombobox*Listbox.background", palette.surface)
        root.option_add("*TCombobox*Listbox.foreground", palette.text)
        root.option_add("*TCombobox*Listbox.selectBackground", palette.accent)
        root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        root.option_add("*TCombobox*Listbox.font", (ui_family, 11))
    except tk.TclError:
        pass

    # Named fonts (affects tk.Text/menus and default widgets).
    for name, size, weight in (
        ("TkDefaultFont", 11, "normal"),
        ("TkTextFont", 11, "normal"),
        ("TkMenuFont", 11, "normal"),
        ("TkHeadingFont", 10, "bold"),
        ("TkCaptionFont", 10, "normal"),
        ("TkSmallCaptionFont", 9, "normal"),
        ("TkTooltipFont", 9, "normal"),
    ):
        try:
            font = tkfont.nametofont(name)
            font.configure(family=ui_family, size=size, weight=weight)
        except tk.TclError:
            pass

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    ui = (ui_family, 11)
    ui_bold = (ui_family, 11, "bold")
    small = (ui_family, 10)
    small_bold = (ui_family, 10, "bold")

    style.configure(".", background=palette.bg, foreground=palette.text,
                    font=ui, bordercolor=palette.border,
                    focuscolor=palette.accent)
    style.configure("App.TFrame", background=palette.bg)
    style.configure("Card.TFrame", background=palette.surface)
    style.configure("Surface.TFrame", background=palette.surface)
    style.configure("TFrame", background=palette.bg)
    style.configure("TLabel", background=palette.bg, foreground=palette.text,
                    font=ui)
    style.configure("Card.TLabel", background=palette.surface,
                    foreground=palette.text, font=ui)
    style.configure("Muted.TLabel", background=palette.surface,
                    foreground=palette.muted, font=small)
    style.configure("CardTitle.TLabel", background=palette.surface,
                    foreground=palette.text, font=small_bold)
    style.configure("Summary.TLabel", background=palette.surface,
                    foreground=palette.text, font=(ui_family, 11, "bold"))
    style.configure("Section.TLabel", background=palette.surface,
                    foreground=palette.accent, font=small_bold)
    style.configure("Status.TLabel", background=palette.surface,
                    foreground=palette.muted, font=small)
    style.configure("Brand.TLabel", background=palette.header_start,
                    foreground="#ffffff", font=(ui_family, 20, "bold"))
    style.configure("BrandSub.TLabel", background=palette.header_start,
                    foreground=palette.header_sub, font=(ui_family, 10))

    # Buttons ---------------------------------------------------------
    button_base = dict(borderwidth=0, focusthickness=0, padding=(13, 7),
                       font=ui)
    style.configure("TButton", background=palette.surface_alt,
                    foreground=palette.text, **button_base)
    style.map("TButton",
              background=[("active", palette.accent_soft),
                          ("pressed", palette.border),
                          ("disabled", palette.surface_alt)],
              foreground=[("disabled", palette.muted)])
    style.configure("Card.TButton", background=palette.surface_alt,
                    foreground=palette.text, **button_base)
    style.map("Card.TButton",
              background=[("active", palette.accent_soft),
                          ("pressed", palette.border),
                          ("disabled", palette.surface_alt)],
              foreground=[("disabled", palette.muted)])
    style.configure("Accent.TButton", background=palette.accent,
                    foreground=palette.accent_text, borderwidth=0,
                    focusthickness=0, padding=(16, 8),
                    font=(ui_family, 11, "bold"))
    style.map("Accent.TButton",
              background=[("active", palette.accent_hover),
                          ("pressed", palette.accent_hover),
                          ("disabled", palette.border)],
              foreground=[("disabled", palette.muted)])
    style.configure("Ghost.TButton", background=palette.surface,
                    foreground=palette.accent, borderwidth=0,
                    focusthickness=0, padding=(10, 6), font=small_bold)
    style.map("Ghost.TButton",
              background=[("active", palette.accent_soft),
                          ("pressed", palette.border)])
    style.configure("Pager.TButton", background=palette.surface,
                    foreground=palette.muted, borderwidth=0,
                    focusthickness=0, padding=(8, 4), font=small)
    style.map("Pager.TButton",
              background=[("active", palette.accent_soft),
                          ("pressed", palette.border)],
              foreground=[("active", palette.accent)])

    # Inputs ----------------------------------------------------------
    style.configure("TEntry", fieldbackground=palette.surface,
                    foreground=palette.text, bordercolor=palette.border,
                    lightcolor=palette.border, darkcolor=palette.border,
                    padding=(8, 6), insertwidth=2)
    style.map("TEntry",
              bordercolor=[("focus", palette.accent)],
              lightcolor=[("focus", palette.accent)],
              darkcolor=[("focus", palette.accent)])
    style.configure("TCombobox", fieldbackground=palette.surface,
                    background=palette.surface_alt, foreground=palette.text,
                    arrowcolor=palette.muted, bordercolor=palette.border,
                    lightcolor=palette.border, darkcolor=palette.border,
                    padding=(8, 5), selectbackground=palette.accent_soft,
                    selectforeground=palette.text)
    style.map("TCombobox",
              fieldbackground=[("readonly", palette.surface),
                               ("disabled", palette.surface_alt)],
              background=[("active", palette.accent_soft)],
              bordercolor=[("focus", palette.accent)],
              lightcolor=[("focus", palette.accent)],
              darkcolor=[("focus", palette.accent)])
    style.configure("TMenubutton", background=palette.surface_alt,
                    foreground=palette.text, arrowcolor=palette.muted,
                    borderwidth=0, padding=(12, 7), font=ui)
    style.map("TMenubutton",
              background=[("active", palette.accent_soft),
                          ("pressed", palette.border)])
    style.configure("Card.TMenubutton", background=palette.surface_alt,
                    foreground=palette.text, arrowcolor=palette.muted,
                    borderwidth=0, padding=(12, 7), font=ui)
    style.map("Card.TMenubutton",
              background=[("active", palette.accent_soft),
                          ("pressed", palette.border)])

    for style_name in ("TCheckbutton", "TRadiobutton"):
        style.configure(style_name, background=palette.bg,
                        foreground=palette.text, font=ui, padding=(4, 4))
        style.map(style_name, background=[("active", palette.bg)])
    for style_name in ("Card.TCheckbutton", "Card.TRadiobutton"):
        style.configure(style_name, background=palette.surface,
                        foreground=palette.text, font=ui, padding=(4, 4))
        style.map(style_name, background=[("active", palette.surface)])

    # Table / tree ----------------------------------------------------
    try:
        linespace = tkfont.nametofont("TkDefaultFont").metrics("linespace")
    except tk.TclError:
        linespace = 16
    style.configure("Treeview", background=palette.surface,
                    fieldbackground=palette.surface, foreground=palette.text,
                    rowheight=max(26, linespace + 10), borderwidth=0,
                    relief="flat", font=ui)
    style.map("Treeview",
              background=[("selected", palette.select_bg)],
              foreground=[("selected", palette.select_fg)])
    style.configure("Treeview.Heading", background=palette.surface_alt,
                    foreground=palette.muted, relief="flat", borderwidth=0,
                    font=small_bold, padding=(8, 8))
    style.map("Treeview.Heading",
              background=[("active", palette.accent_soft)],
              foreground=[("active", palette.accent)])

    # Notebook / paned / scrollbars / progress ------------------------
    style.configure("TNotebook", background=palette.surface,
                    borderwidth=0, tabmargins=(0, 4, 0, 0))
    style.configure("TNotebook.Tab", background=palette.surface_alt,
                    foreground=palette.muted, padding=(16, 8),
                    borderwidth=0, font=small)
    style.map("TNotebook.Tab",
              background=[("selected", palette.surface),
                          ("active", palette.accent_soft)],
              foreground=[("selected", palette.accent),
                          ("active", palette.text)])
    style.configure("TPanedwindow", background=palette.bg)
    style.configure("Sash", sashthickness=6, gripcount=0)
    style.configure("TScrollbar", background=palette.border,
                    troughcolor=palette.surface, bordercolor=palette.surface,
                    darkcolor=palette.surface, lightcolor=palette.surface,
                    arrowcolor=palette.muted, gripcount=0)
    style.map("TScrollbar",
              background=[("active", palette.muted),
                          ("pressed", palette.accent)])
    style.configure("TProgressbar", background=palette.accent,
                    troughcolor=palette.surface_alt,
                    bordercolor=palette.surface_alt,
                    lightcolor=palette.accent, darkcolor=palette.accent,
                    thickness=8)
    style.configure("TSeparator", background=palette.border)
    style.configure("TLabelframe", background=palette.surface,
                    bordercolor=palette.border, relief="solid",
                    borderwidth=1)
    style.configure("TLabelframe.Label", background=palette.surface,
                    foreground=palette.muted, font=small_bold)
    return theme


def header_gradient(canvas: tk.Canvas, palette: Palette,
                    width: int, height: int) -> None:
    """Paint the top brand gradient."""
    canvas.delete("all")
    if width <= 1:
        return
    steps = 72
    for i in range(steps):
        t = i / float(steps - 1)
        color = _mix(palette.header_start, palette.header_end, t)
        x0 = int(i * width / steps)
        x1 = int((i + 1) * width / steps) + 1
        canvas.create_rectangle(x0, 0, x1, height, outline="", fill=color)
    # Subtle bottom accent line
    canvas.create_rectangle(0, height - 3, width, height,
                            outline="", fill=palette.accent)


def configure_treeview_tags(tree: ttk.Treeview, palette: Palette) -> None:
    for category, color in CATEGORY_COLORS.items():
        tree.tag_configure("cat_%d" % int(category), background=color)
    tree.tag_configure("error", foreground=palette.danger)
    tree.tag_configure("truncated", background=palette.warning_bg)
