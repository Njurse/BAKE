"""Generic form dialog plus the skeleton panel shown by each menu option."""

import re
import tkinter as tk
from tkinter import filedialog, ttk

from . import theme
from .widgets import Chip, divider

_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _center(window, parent):
    window.update_idletasks()
    w, h = window.winfo_reqwidth(), window.winfo_reqheight()
    x = parent.winfo_x() + (parent.winfo_width() - w) // 2
    y = parent.winfo_y() + (parent.winfo_height() - h) // 3
    window.geometry(f"+{max(0, x)}+{max(0, y)}")


class FormDialog(tk.Toplevel):
    """Modal form. Returns a dict of field values, or None on Cancel."""

    def __init__(self, parent, title, fields, initial=None, icon=None, extra=None):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(parent)
        self.fields = list(fields)
        self.widgets = {}
        self.initial = dict(initial or {})
        self.extra = dict(extra or {})
        self.result = None
        self._error = tk.StringVar()

        header = tk.Frame(self, bg=theme.HDR)
        header.pack(fill="x")
        tk.Frame(header, width=4, bg=theme.AC).pack(side="left", fill="y",
                                                     padx=(14, 10), pady=(11, 10))
        if icon:
            tk.Label(header, image=icon, bg=theme.HDR).pack(side="left", padx=(0, 8))
        tk.Label(header, text=title, bg=theme.HDR, fg=theme.TX,
                 font=theme.TITLE_FONT).pack(side="left", pady=(10, 8))
        divider(self).pack(fill="x")

        body = tk.Frame(self, bg=theme.BG)
        body.pack(fill="x", padx=18, pady=(10, 8))
        for row, field in enumerate(self.fields):
            self._add_field(body, field, row)

        divider(self).pack(fill="x")
        tk.Label(self, textvariable=self._error, bg=theme.BG, fg=theme.ERR,
                 font=theme.SUB_FONT, anchor="w").pack(fill="x", padx=18, pady=(6, 0))

        buttons = tk.Frame(self, bg=theme.BG)
        buttons.pack(fill="x", padx=18, pady=(6, 14))
        ttk.Button(buttons, text="Cancel", style="SDK.TButton",
                   command=self._cancel).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Continue", style="Close.TButton",
                   command=self._confirm).pack(side="right")

        self.bind("<Escape>", lambda e: self._cancel())
        _center(self, parent)

    def _add_field(self, parent, field, row):
        tk.Label(parent, text=field.label, bg=theme.BG, fg=theme.MU,
                 font=theme.LABEL_FONT, anchor="w").grid(row=row, column=0,
                 sticky="w", pady=(4, 0))
        value = self.initial.get(field.key, field.default)
        cell = tk.Frame(parent, bg=theme.BG)
        cell.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=(4, 0))

        if field.kind == "int":
            widget = ttk.Spinbox(cell, from_=0, to=9999, width=22)
            widget.set(str(value))
        elif field.kind == "choice":
            choices = tuple(field.choices) + tuple(self.extra.get(field.key, ()))
            widget = ttk.Combobox(cell, values=choices, state="readonly", width=20)
            widget.set(str(value) if str(value) in choices else (choices[0] if choices else ""))
        elif field.kind in ("file", "dir"):
            holder = tk.Frame(cell, bg=theme.BG)
            holder.pack(fill="x")
            widget = ttk.Entry(holder, width=24)
            widget.insert(0, str(value))
            widget.pack(side="left")
            pick = (filedialog.askopenfilename if field.kind == "file"
                    else filedialog.askdirectory)
            ttk.Button(holder, text="\u2026", style="SDK.TButton", width=3,
                       command=lambda: self._pick(widget, pick)).pack(side="left", padx=(4, 0))
        else:
            widget = ttk.Entry(cell, width=28)
            widget.insert(0, str(value))
            if field.placeholder and not str(value):
                widget.configure(foreground=theme.MU)
        widget.pack(side="left", fill="x") if field.kind not in ("file", "dir") else None
        self.widgets[field.key] = widget
        if field.help:
            tk.Label(parent, text=field.help, bg=theme.BG, fg=theme.MU,
                     font=theme.SUB_FONT, anchor="w").grid(row=row, column=2,
                     sticky="w", padx=(10, 0), pady=(5, 0))
        parent.columnconfigure(1, weight=1)

    def _pick(self, widget, chooser):
        chosen = chooser(parent=self)
        if chosen:
            widget.delete(0, "end")
            widget.insert(0, chosen)

    def _read(self):
        values = {}
        for field in self.fields:
            widget = self.widgets[field.key]
            if field.kind == "int":
                values[field.key] = widget.get().strip()
            else:
                values[field.key] = widget.get().strip()
        return values

    def _confirm(self):
        self._error.set("")
        values = self._read()
        for field in self.fields:
            value = values[field.key]
            if field.required and not value:
                self._error.set(f"{field.label} is required.")
                return
            if field.kind == "int" and value and not value.isdigit():
                self._error.set(f"{field.label} must be a whole number.")
                return
            if field.key == "name" and value and not _NAME_RE.match(value):
                self._error.set("Use letters, digits and underscore only.")
                return
        if "name" in values:
            values["name"] = values["name"].upper()
        self.result = values
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    def show(self):
        self.grab_set()
        self.wait_window(self)
        return self.result


class SkeletonDialog(tk.Toplevel):
    """Polished placeholder for a menu option whose execution is stubbed.

    Shows what the row will do and the exact command that will be launched,
    so wiring the real behaviour later is a one-line change in app.py.
    """

    def __init__(self, parent, action, commands, values=None, icon=None):
        super().__init__(parent)
        self.title(action.label.rstrip("\u2026"))
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(parent)

        head = tk.Frame(self, bg=theme.HDR)
        head.pack(fill="x")
        tk.Frame(head, width=4, bg=theme.AC).pack(side="left", fill="y",
                                                   padx=(14, 10), pady=(12, 11))
        if icon:
            tk.Label(head, image=icon, bg=theme.HDR).pack(side="left", padx=(0, 10))
        text = tk.Frame(head, bg=theme.HDR)
        text.pack(side="left", pady=(10, 8))
        tk.Label(text, text=action.label.rstrip("\u2026"), bg=theme.HDR,
                 fg=theme.TX, font=theme.TITLE_FONT).pack(anchor="w")
        tk.Label(text, text=action.summary or "BAKE tool launcher row.",
                 bg=theme.HDR, fg=theme.MU, font=theme.SUB_FONT,
                 wraplength=380, justify="left", anchor="w").pack(anchor="w", pady=(2, 0))

        tags = tk.Frame(self, bg=theme.BG)
        tags.pack(fill="x", padx=20, pady=(10, 2))
        Chip(tags, action.section, accent=True).pack(side="left")
        Chip(tags, action.kind).pack(side="left", padx=(6, 0))

        divider(self).pack(fill="x", padx=20, pady=(10, 8))

        if values:
            tk.Label(self, text="FORM VALUES", bg=theme.BG, fg=theme.MU,
                     font=theme.HDR_FONT, anchor="w").pack(fill="x", padx=20)
            for key, value in values.items():
                if value in ("", None):
                    continue
                tk.Label(self, text=f"  {key}: {value}", bg=theme.BG, fg=theme.ROW_FG,
                         font=theme.ROW_FONT, anchor="w").pack(fill="x", padx=20)

        tk.Label(self, text="PLANNED COMMAND", bg=theme.BG, fg=theme.MU,
                 font=theme.HDR_FONT, anchor="w").pack(fill="x", padx=20,
                 pady=(10, 2))
        box = tk.Text(self, height=max(2, min(7, len(commands) * 2)), width=54,
                      bg=theme.HDR, fg=theme.ROW_FG, font=theme.LOG_FONT,
                      relief="flat", wrap="word", padx=8, pady=6)
        box.pack(fill="both", padx=20)
        body = "\n".join(command or "(no command - opens directly)"
                         for command in commands) or "(no command - opens directly)"
        box.insert("1.0", body)
        box.configure(state="disabled")

        tk.Label(self, text="Skeleton row - execution wiring is stubbed for this pass.",
                 bg=theme.BG, fg=theme.MU, font=theme.SUB_FONT,
                 anchor="w").pack(fill="x", padx=20, pady=(10, 0))

        buttons = tk.Frame(self, bg=theme.BG)
        buttons.pack(fill="x", padx=20, pady=(8, 16))
        ttk.Button(buttons, text="Close", style="Close.TButton",
                   command=self.destroy).pack(side="right")

        self.bind("<Escape>", lambda e: self.destroy())
        _center(self, parent)
        self.grab_set()

    def show(self):
        self.wait_window(self)
