"""Themed response windows: message boxes, confirmations and launch toasts."""

import tkinter as tk
from tkinter import ttk

from . import theme, widgets


def center(window, parent, y_bias=3):
    window.update_idletasks()
    w, h = window.winfo_reqwidth(), window.winfo_reqheight()
    x = parent.winfo_x() + (parent.winfo_width() - w) // 2
    y = parent.winfo_y() + (parent.winfo_height() - h) // y_bias
    window.geometry(f"+{max(0, x)}+{max(0, y)}")


class Dialog(tk.Toplevel):
    """Modal themed dialog with a teal (or red) header bar."""

    def __init__(self, parent, title, message, icon=None, kind="info", confirm=False):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(parent)
        self.result = False
        accent = theme.ERR if kind == "error" else (
            theme.OK if kind == "success" else theme.AC)

        bar = tk.Frame(self, bg=theme.HDR)
        bar.pack(fill="x")
        tk.Frame(bar, width=4, bg=accent).pack(side="left", fill="y",
                                               padx=(14, 10), pady=(12, 11))
        head = tk.Frame(bar, bg=theme.HDR)
        head.pack(side="left", pady=(10, 8))
        tk.Label(head, text=title, bg=theme.HDR, fg=theme.TX,
                 font=theme.TITLE_FONT).pack(anchor="w")
        tk.Label(head, text=kind.upper(), bg=theme.HDR, fg=accent,
                 font=theme.CHIP_FONT).pack(anchor="w")

        body = tk.Frame(self, bg=theme.BG)
        body.pack(fill="x", padx=20, pady=(16, 12))
        if icon:
            tk.Label(body, image=icon, bg=theme.BG).pack(side="left",
                                                          anchor="n", padx=(0, 12))
        tk.Label(body, text=message, bg=theme.BG, fg=theme.ROW_FG,
                 font=theme.LABEL_FONT, wraplength=360, justify="left",
                 anchor="w").pack(side="left")

        widgets.divider(self).pack(fill="x", padx=20)
        buttons = tk.Frame(self, bg=theme.BG)
        buttons.pack(fill="x", padx=20, pady=(10, 14))
        if confirm:
            ttk.Button(buttons, text="Cancel", style="SDK.TButton",
                       command=self._cancel).pack(side="right", padx=(8, 0))
            ttk.Button(buttons, text="Continue", style="Close.TButton",
                       command=self._accept).pack(side="right")
        else:
            ttk.Button(buttons, text="Close", style="Close.TButton",
                       command=self._accept).pack(side="right")
        self.bind("<Escape>", lambda e: self._cancel())
        center(self, parent)

    def _accept(self):
        self.result = True
        self.destroy()

    def _cancel(self):
        self.result = False
        self.destroy()

    def show(self):
        self.grab_set()
        self.wait_window(self)
        return self.result


def message(parent, title, text, icon=None, kind="info"):
    return Dialog(parent, title, text, icon, kind=kind, confirm=False).show()


def confirm(parent, title, text, icon=None):
    return Dialog(parent, title, text, icon, confirm=True).show()


class Toast(tk.Toplevel):
    """Small non-modal confirmation that a tool was launched. Self-destroys."""

    def __init__(self, parent, title, message, icon=None, ok=True):
        super().__init__(parent)
        self.overrideredirect(True)
        self.configure(bg=theme.AC if ok else theme.ERR)
        outer = tk.Frame(self, bg=theme.BG)
        outer.pack(padx=1, pady=1)

        row = tk.Frame(outer, bg=theme.BG)
        row.pack(fill="x", padx=12, pady=(10, 4))
        if icon:
            tk.Label(row, image=icon, bg=theme.BG).pack(side="left", padx=(0, 9))
        text = tk.Frame(row, bg=theme.BG)
        text.pack(side="left")
        tk.Label(text, text=title, bg=theme.BG, fg=theme.TX,
                 font=theme.HDR_FONT).pack(anchor="w")
        tk.Label(text, text=message, bg=theme.BG, fg=theme.MU,
                 font=theme.SUB_FONT).pack(anchor="w")

        widgets.divider(outer).pack(fill="x", padx=12, pady=(2, 8))
        self.update_idletasks()
        x = parent.winfo_rootx() + parent.winfo_width() - self.winfo_reqwidth() - 14
        y = parent.winfo_rooty() + parent.winfo_height() - self.winfo_reqheight() - 14
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.after(2600, self.destroy)
