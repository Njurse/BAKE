"""Teal-and-white theme for the BAKE SDK launcher.

A white canvas with teal highlights. The layout vocabulary mirrors the JERICHO
setup window, but the palette is light so both read as one product family.

This is the *only* module that knows about ttk styling. Every other module
imports the colour constants from here, never hard-codes a hex value.
"""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# --- palette -----------------------------------------------------------------
# Dark, moody JERICHO palette. Background and midground are deep teal-blacks;
# the bright teal accent carries all the highlights.
BG = "#101a19"        # window / dialog background
INSET = "#0c1413"     # recessed list interior (darker than BG)
HDR = "#182725"       # header / footer band, log surfaces
CARD = "#1e3733"      # teal hover wash
LINE = "#2b4541"      # separators and borders
FRAME_HI = "#36534e"  # bevel highlight edge
FRAME_LO = "#070e0d"  # bevel shadow edge
TX = "#e6f5f1"        # headings and hovered row text (pale teal)
ROW_FG = "#c3d8d3"    # normal row text
MU = "#7fa39c"        # section headers and form labels
DIS = "#4f6b66"       # disabled rows
AC = "#00b3a4"        # bright JERICHO teal: focus, progress, buttons
AC_DK = "#00877d"     # pressed / hovered accent
ERR = "#e8615a"
OK = "#4cd9a0"

ON_ACCENT = "#071210"  # dark ink on teal buttons and chips

# --- fonts (filled in by init()) ---------------------------------------------
ROW_FONT = ("Segoe UI", 9)
HDR_FONT = ("Segoe UI", 8, "bold")
LABEL_FONT = ("Segoe UI", 9)
TITLE_FONT = ("Segoe UI", 14, "bold")
SUB_FONT = ("Segoe UI", 8)
LOG_FONT = ("Consolas", 9)
CHIP_FONT = ("Segoe UI", 8, "bold")


def init(root):
    """Pick available font families and configure the ttk styles.

    Returns the ttk.Style object. Falls back to Tk's default families exactly
    the way jericho_setup/gui.py falls back from Bahnschrift to Segoe UI.
    """
    global ROW_FONT, HDR_FONT, LABEL_FONT, TITLE_FONT, SUB_FONT, LOG_FONT, CHIP_FONT

    fams = set(tkfont.families(root))
    ui = "Segoe UI" if "Segoe UI" in fams else "TkDefaultFont"
    mono = next((f for f in ("Consolas", "Courier New") if f in fams), "TkFixedFont")

    ROW_FONT = (ui, 9)
    HDR_FONT = (ui, 8, "bold")
    LABEL_FONT = (ui, 9)
    TITLE_FONT = (ui, 14, "bold")
    SUB_FONT = (ui, 8)
    LOG_FONT = (mono, 9)
    CHIP_FONT = (ui, 8, "bold")

    style = ttk.Style(root)
    style.theme_use("clam")

    # Every ttk widget that can appear in a form or log gets the same palette.
    for name in ("TEntry", "TSpinbox", "TCombobox"):
        style.configure(name, fieldbackground=BG, background=BG, foreground=TX,
                        arrowcolor=AC, bordercolor=LINE,
                        lightcolor=LINE, darkcolor=LINE, padding=(6, 3))
        style.map(name, fieldbackground=[("readonly", BG), ("focus", BG)],
                  foreground=[("readonly", TX)])

    root.option_add("*TCombobox*Listbox.background", BG)
    root.option_add("*TCombobox*Listbox.foreground", TX)
    root.option_add("*TCombobox*Listbox.selectBackground", AC)
    root.option_add("*TCombobox*Listbox.selectForeground", ON_ACCENT)
    root.option_add("*Menu.background", HDR)
    root.option_add("*Menu.foreground", TX)
    root.option_add("*Menu.activeBackground", CARD)
    root.option_add("*Menu.activeForeground", TX)
    root.option_add("*Menu.selectColor", AC)

    style.configure("SDK.TButton", background=BG, foreground=TX,
                    bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                    padding=(12, 4))
    style.map("SDK.TButton", background=[("active", CARD)],
              foreground=[("active", TX)])

    style.configure("Close.TButton", background=AC, foreground=ON_ACCENT,
                    bordercolor=AC_DK, lightcolor=AC, darkcolor=AC_DK,
                    padding=(14, 4))
    style.map("Close.TButton", background=[("active", AC_DK)],
              foreground=[("active", ON_ACCENT)])

    style.configure("SDK.Vertical.TScrollbar", background=CARD,
                    troughcolor=INSET, bordercolor=LINE, arrowcolor=AC)
    style.configure("SDK.Horizontal.TProgressbar", background=AC,
                    troughcolor=CARD, bordercolor=LINE,
                    lightcolor=AC, darkcolor=AC_DK)

    return style
