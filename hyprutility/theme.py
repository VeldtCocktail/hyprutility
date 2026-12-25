"""Unified design system for hyprutility (see agents gui-design skill).

Tokens and ttk styling only; no behaviour. Dark is the default, light
uses the same layout. Tk has no true rounded corners, so cards and
controls are flat surfaces separated by 1px borders and whitespace.
"""
from __future__ import annotations

import os
import subprocess
import sys

TOKENS = {
    "dark": {
        "bg": "#16171B", "surface": "#1E2026", "surface_2": "#262933",
        "border": "#333743", "text": "#EDEEF2", "muted": "#A3A9B8",
        "accent": "#8B9DFF", "accent_hover": "#A3B2FF",
        "on_accent": "#10131F", "success": "#7BD88F",
        "warning": "#E5C07B", "danger": "#F28B82",
        "selected": "#2E3550",  # accent ~15% over surface
    },
    "light": {
        "bg": "#F4F5F7", "surface": "#FFFFFF", "surface_2": "#ECEEF2",
        "border": "#D8DBE2", "text": "#1B1D23", "muted": "#5F6675",
        "accent": "#4F6BED", "accent_hover": "#3D59D6",
        "on_accent": "#FFFFFF", "success": "#2E7D46",
        "warning": "#9A6B14", "danger": "#C0392B",
        "selected": "#DCE4FC",
    },
}

# 8pt spacing grid / geometry from the skill.
PAD_WINDOW = 20
PAD_CARD = 16
GAP = 12
SIDEBAR_WIDTH = 216
HEADER_HEIGHT = 56
ROW_HEIGHT = 40


def detect_mode() -> str:
    """OS colour-scheme preference where detectable, else dark."""
    gtk = os.environ.get("GTK_THEME", "").lower()
    if "dark" in gtk:
        return "dark"
    if "light" in gtk:
        return "light"
    try:
        if sys.platform.startswith("linux"):
            out = subprocess.run(
                ["gsettings", "get", "org.gnome.desktop.interface",
                 "color-scheme"], capture_output=True, text=True, timeout=2)
            if "prefer-light" in out.stdout:
                return "light"
            if "prefer-dark" in out.stdout:
                return "dark"
        elif sys.platform == "darwin":
            out = subprocess.run(["defaults", "read", "-g",
                                  "AppleInterfaceStyle"],
                                 capture_output=True, text=True, timeout=2)
            return "dark" if "Dark" in out.stdout else "light"
        elif sys.platform.startswith("win"):
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
    except Exception:  # noqa: BLE001 - detection is best-effort
        pass
    return "dark"


def font_family(root) -> str:
    try:
        from tkinter import font as tkfont
        families = set(tkfont.families(root))
    except Exception:  # noqa: BLE001
        families = set()
    for name in ("Inter", "Inter Display", "Noto Sans", "DejaVu Sans",
                 "Segoe UI", "Helvetica Neue"):
        if name in families:
            return name
    return "TkDefaultFont"


def apply_theme(root, mode: str) -> dict:
    """Style every ttk widget class from the tokens; returns the tokens."""
    from tkinter import ttk

    t = TOKENS[mode]
    fam = font_family(root)
    body = (fam, -13)
    small = (fam, -12)
    semibold = (fam, -13, "bold")
    root.configure(bg=t["bg"])
    # Menus, combobox popdowns, text widgets created later.
    root.option_add("*background", t["surface"])
    root.option_add("*foreground", t["text"])
    root.option_add("*selectBackground", t["selected"])
    root.option_add("*selectForeground", t["text"])
    root.option_add("*font", body)

    style = ttk.Style(root)
    style.theme_use("clam")  # most styleable built-in theme
    style.configure(".", background=t["bg"], foreground=t["text"],
                    font=body, bordercolor=t["border"],
                    lightcolor=t["border"], darkcolor=t["bg"],
                    focuscolor=t["accent"], troughcolor=t["surface_2"],
                    fieldbackground=t["surface_2"], insertcolor=t["text"])
    style.configure("TFrame", background=t["bg"])
    style.configure("Card.TFrame", background=t["surface"],
                    borderwidth=0, relief="flat")
    style.configure("Panel.TFrame", background=t["surface"],
                    bordercolor=t["border"], lightcolor=t["border"],
                    darkcolor=t["border"], relief="solid", borderwidth=1)
    style.configure("Header.TFrame", background=t["surface"],
                    bordercolor=t["border"], relief="solid", borderwidth=1)
    style.configure("Sidebar.TFrame", background=t["bg"])
    style.configure("TLabel", background=t["bg"], foreground=t["text"])
    style.configure("Card.TLabel", background=t["surface"],
                    foreground=t["text"])
    style.configure("Muted.TLabel", background=t["bg"], foreground=t["muted"],
                    font=small)
    style.configure("CardMuted.TLabel", background=t["surface"],
                    foreground=t["muted"], font=small)
    style.configure("HeaderMuted.TLabel", background=t["surface"],
                    foreground=t["muted"], font=small)
    style.configure("Title.TLabel", background=t["surface"],
                    foreground=t["text"], font=(fam, -20, "bold"))
    style.configure("Section.TLabel", background=t["surface"],
                    foreground=t["text"], font=(fam, -15, "bold"))
    style.configure("DialogTitle.TLabel", background=t["surface"],
                    foreground=t["text"], font=(fam, -15, "bold"))

    for name, bg, fg, hover in (
            ("TButton", t["surface_2"], t["text"], t["border"]),
            ("Primary.TButton", t["accent"], t["on_accent"], t["accent_hover"]),
            ("Danger.TButton", t["surface"], t["danger"], t["surface_2"])):
        style.configure(name, background=bg, foreground=fg, font=semibold,
                        padding=(12, 7), borderwidth=1,
                        bordercolor=t["border"], relief="flat",
                        focusthickness=1)
        style.map(name,
                  background=[("active", hover), ("pressed", hover),
                              ("disabled", bg)],
                  foreground=[("disabled", t["muted"])],
                  bordercolor=[("focus", t["accent"])])
    for name, fg in (("Nav.TButton", t["muted"]),
                     ("NavSelected.TButton", t["accent"])):
        bg = t["surface_2"] if "Selected" in name else t["bg"]
        style.configure(name, background=bg, foreground=fg, font=body,
                        padding=(12, 10), borderwidth=0, relief="flat",
                        anchor="w")
        style.map(name, background=[("active", t["surface_2"])],
                  foreground=[("active", t["text"])])

    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, fieldbackground=t["surface_2"],
                        background=t["surface_2"], foreground=t["text"],
                        bordercolor=t["border"], borderwidth=1,
                        padding=(12, 8), arrowcolor=t["muted"],
                        insertcolor=t["text"], relief="flat")
        style.map(name, bordercolor=[("focus", t["accent"])],
                  fieldbackground=[("disabled", t["surface"])],
                  foreground=[("disabled", t["muted"])])
    style.configure("TCheckbutton", background=t["surface"],
                    foreground=t["text"], font=body, padding=(4, 6),
                    indicatorbackground=t["surface_2"],
                    indicatorforeground=t["on_accent"],
                    bordercolor=t["border"])
    style.map("TCheckbutton",
              background=[("active", t["surface"])],
              indicatorbackground=[("selected", t["accent"]),
                                   ("active", t["border"])])
    style.configure("Card.TCheckbutton", background=t["surface"])
    style.configure("TRadiobutton", background=t["surface"],
                    foreground=t["text"])
    style.configure("TLabelframe", background=t["surface"],
                    bordercolor=t["border"], borderwidth=1, relief="solid")
    style.configure("TLabelframe.Label", background=t["surface"],
                    foreground=t["muted"], font=small)
    style.configure("Treeview", background=t["surface"],
                    fieldbackground=t["surface"], foreground=t["text"],
                    font=body, rowheight=ROW_HEIGHT, borderwidth=0,
                    bordercolor=t["surface"], lightcolor=t["surface"],
                    darkcolor=t["surface"], relief="flat")
    style.configure("Treeview.Heading", background=t["surface"],
                    foreground=t["muted"], font=(fam, -12, "bold"),
                    padding=(12, 8), borderwidth=0, relief="flat")
    style.map("Treeview", background=[("selected", t["selected"])],
              foreground=[("selected", t["text"])])
    style.map("Treeview.Heading", background=[("active", t["surface_2"])])
    for name in ("TScrollbar", "Vertical.TScrollbar",
                 "Horizontal.TScrollbar"):
        style.configure(name, background=t["border"],
                        troughcolor=t["surface"], borderwidth=0,
                        arrowcolor=t["muted"], relief="flat", width=10)
        style.map(name, background=[("active", t["muted"])])
    style.configure("TNotebook", background=t["bg"], borderwidth=0)
    style.configure("TNotebook.Tab", background=t["surface_2"],
                    foreground=t["muted"], padding=(16, 8), font=body)
    style.map("TNotebook.Tab",
              background=[("selected", t["surface"])],
              foreground=[("selected", t["accent"])])
    style.configure("TSeparator", background=t["border"])
    style.configure("TProgressbar", background=t["accent"],
                    troughcolor=t["surface_2"], borderwidth=0)
    return t
