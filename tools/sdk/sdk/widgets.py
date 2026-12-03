"""Reusable, styled entry widgets.

The "modular entry style" is deliberately tiny: an EntryStyle is a frozen
bundle of colours/padding, STYLES is the named catalogue, and a LinkRow takes
either a name or a style object. Adding a new look means adding one EntryStyle
to STYLES - no row code changes. Icons are optional per row.
"""

import tkinter as tk
from dataclasses import dataclass

from . import theme


@dataclass(frozen=True)
class EntryStyle:
    bg: str = theme.INSET
    fg: str = theme.ROW_FG
    hover_bg: str = theme.CARD
    hover_fg: str = theme.TX
    disabled_fg: str = theme.DIS
    padx: int = 18
    pady: int = 0


def make_styles():
    """Build the catalogue after theme.init() has chosen the font family."""
    return {
        "default": EntryStyle(),
        "primary": EntryStyle(fg=theme.AC, hover_bg=theme.AC,
                              hover_fg=theme.ON_ACCENT),
        "quiet": EntryStyle(fg=theme.MU, hover_bg=theme.CARD,
                            hover_fg=theme.TX),
    }


STYLES = make_styles()


def resolve_style(style):
    return style if isinstance(style, EntryStyle) else STYLES.get(style, STYLES["default"])


class SectionHeader(tk.Frame):
    """Small, bold, uppercase header with a teal tick - quiet but clear."""

    def __init__(self, master, text):
        super().__init__(master, bg=theme.INSET)
        tk.Frame(self, width=3, bg=theme.AC).pack(side="left", fill="y",
                                                   padx=(12, 8), pady=1)
        tk.Label(self, text=text.upper(), anchor="w", bg=theme.INSET, fg=theme.MU,
                 font=theme.HDR_FONT).pack(side="left")


def divider(master):
    return tk.Frame(master, height=1, bg=theme.LINE)


def bevel_frame(master, sunken=True, inner_bg=None):
    """Return (outer, inner): a classic 1px bevel around a recessed panel.

    Sunken panels are dark on top/left and light on bottom/right, the way the
    Source SDK's link list is framed. `inner` is where callers pack content.
    """
    top_left = theme.FRAME_LO if sunken else theme.FRAME_HI
    bottom_right = theme.FRAME_HI if sunken else theme.FRAME_LO
    outer = tk.Frame(master, bg=top_left)
    tk.Frame(outer, height=1, bg=top_left).pack(side="top", fill="x")
    tk.Frame(outer, height=1, bg=bottom_right).pack(side="bottom", fill="x")
    tk.Frame(outer, width=1, bg=top_left).pack(side="left", fill="y")
    tk.Frame(outer, width=1, bg=bottom_right).pack(side="right", fill="y")
    inner = tk.Frame(outer, bg=inner_bg or (theme.INSET if sunken else theme.BG))
    inner.pack(side="left", fill="both", expand=True)
    return outer, inner


class Chip(tk.Label):
    """A small teal-tinted tag used in skeleton panels."""

    def __init__(self, master, text, accent=False):
        super().__init__(master, text=text.upper(), bg=theme.AC if accent else theme.CARD,
                         fg=theme.ON_ACCENT if accent else theme.AC,
                         font=theme.CHIP_FONT, padx=6, pady=1)


class Tooltip:
    """Delayed, boundary-safe popup that never steals focus."""

    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self.after_id = None
        self.window = None

    def schedule(self):
        self.cancel()
        self.after_id = self.widget.after(450, self.show)

    def cancel(self):
        if self.after_id:
            self.widget.after_cancel(self.after_id)
            self.after_id = None

    def show(self):
        if self.window or not self.text:
            return
        root = self.widget.winfo_toplevel()
        win = tk.Toplevel(root)
        win.overrideredirect(True)
        win.configure(bg=theme.AC)
        label = tk.Label(win, text=self.text, bg=theme.TX, fg=theme.ON_ACCENT,
                         font=theme.SUB_FONT, justify="left", wraplength=240,
                         padx=8, pady=5)
        label.pack(padx=1, pady=1)
        win.update_idletasks()
        x = self.widget.winfo_pointerx() + 12
        y = self.widget.winfo_pointery() + 16
        win.geometry(f"+{x}+{y}")
        self.window = win

    def hide(self):
        self.cancel()
        if self.window:
            self.window.destroy()
            self.window = None


class LinkRow(tk.Label):
    """A clickable menu row: optional 16x16 icon, hover/focus states, tooltip.

    `image` may be None for a text-only row. Pass a fixed 16x16 spacer image
    for those rows so the text still lines up with icon rows.
    """

    def __init__(self, master, text, command, image=None, style="default", tooltip=""):
        self.style = resolve_style(style)
        super().__init__(
            master, text="  " + text, image=image,
            compound="left" if image else "none", anchor="w",
            bg=self.style.bg, fg=self.style.fg, font=theme.ROW_FONT,
            padx=self.style.padx, pady=self.style.pady, cursor="hand2",
            takefocus=1, highlightthickness=0,
            highlightbackground=theme.AC, highlightcolor=theme.AC,
        )
        self._command = command
        self._enabled = True
        self._why = ""
        self._tooltip = Tooltip(self, tooltip) if tooltip else None
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)
        self.bind("<Return>", self._click)
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<ButtonPress>", lambda e: self._hide_tip())

    # -- state ---------------------------------------------------------------
    def set_enabled(self, on, why=""):
        self._enabled = bool(on)
        self._why = "" if on else why
        self.config(fg=self.style.fg if on else self.style.disabled_fg,
                    cursor="hand2" if on else "arrow")
        if not on:
            self._hide_tip()

    def refresh(self):
        """Re-apply colours after a hover or enable change."""
        self.config(bg=self.style.bg, fg=self.style.fg if self._enabled
                    else self.style.disabled_fg)

    # -- events --------------------------------------------------------------
    def _enter(self, event):
        if self._enabled:
            self.config(bg=self.style.hover_bg, fg=self.style.hover_fg)
        self._show_tip()

    def _leave(self, event):
        self.config(bg=self.style.bg,
                    fg=self.style.fg if self._enabled else self.style.disabled_fg)
        self._hide_tip()

    def _click(self, event):
        if self._enabled:
            self._hide_tip()
            self._command()

    def _focus_in(self, event):
        self.config(highlightthickness=1)
        if self._enabled:
            self.config(bg=self.style.hover_bg, fg=self.style.hover_fg)

    def _focus_out(self, event):
        self.config(highlightthickness=0)
        self.config(bg=self.style.bg,
                    fg=self.style.fg if self._enabled else self.style.disabled_fg)

    def _show_tip(self):
        if not self._tooltip:
            return
        text = self._tooltip.text
        if not self._enabled and self._why:
            text = f"{text} — {self._why}" if text else self._why
        self._tooltip.text = text
        self._tooltip.schedule()

    def _hide_tip(self):
        if self._tooltip:
            self._tooltip.hide()
