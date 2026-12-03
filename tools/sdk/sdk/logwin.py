"""Themed Toplevel that streams a running job's output.

Never blocks the Tk main loop: runner.start_job puts events on a queue and
this window polls it with after(50, ...).
"""

import os
import queue
import tkinter as tk
from tkinter import ttk

from . import theme, widgets
from .dialogs import center

_ERROR_STARTS = ("error", "traceback", "systemexit", "fatal", "exception")


class LogWindow(tk.Toplevel):
    def __init__(self, parent, action, repo, icon=None, on_done=None):
        super().__init__(parent)
        self.action, self.repo = action, repo
        self.title(action.label.rstrip("\u2026") + " - running")
        self.configure(bg=theme.BG)
        self.geometry("760x460")
        self.resizable(True, False)
        self.transient(parent)
        self.q = queue.Queue()
        self.lines = []
        self.done = False
        self.on_done = on_done
        self.cmd = tk.StringVar(value="starting\u2026")

        # --- header band -----------------------------------------------------
        bar = tk.Frame(self, bg=theme.HDR)
        bar.pack(fill="x")
        tk.Frame(bar, width=4, bg=theme.AC).pack(side="left", fill="y",
                                                 padx=(14, 10), pady=(11, 11))
        if icon:
            tk.Label(bar, image=icon, bg=theme.HDR).pack(side="left", padx=(0, 10))
        head = tk.Frame(bar, bg=theme.HDR)
        head.pack(side="left", pady=(9, 8))
        tk.Label(head, text=action.label.rstrip("\u2026"), bg=theme.HDR,
                 fg=theme.TX, font=theme.TITLE_FONT).pack(anchor="w")
        tk.Label(head, text=f"{action.section}  /  {action.kind} job",
                 bg=theme.HDR, fg=theme.MU, font=theme.SUB_FONT).pack(anchor="w")
        self.status = tk.Label(bar, text=" RUNNING ", bg=theme.AC,
                               fg=theme.ON_ACCENT, font=theme.HDR_FONT, padx=8)
        self.status.pack(side="right", padx=(0, 14))

        self.progress = ttk.Progressbar(self, style="SDK.Horizontal.TProgressbar",
                                        mode="indeterminate")
        self.progress.pack(fill="x")
        self.progress.start(12)

        # --- command preview -------------------------------------------------
        cmd_box = tk.Frame(self, bg=theme.BG)
        cmd_box.pack(fill="x", padx=16, pady=(10, 4))
        tk.Label(cmd_box, text="COMMAND", bg=theme.BG, fg=theme.MU,
                 font=theme.HDR_FONT).pack(anchor="w")
        ttk.Entry(cmd_box, textvariable=self.cmd, state="readonly",
                  font=theme.LOG_FONT).pack(fill="x", pady=(3, 0))

        # --- footer (docked first so the expanding log cannot steal its space)
        self.footer = tk.Frame(self, bg=theme.BG)
        self.footer.pack(fill="x", padx=16, pady=(4, 12), side="bottom")
        ttk.Button(self.footer, text="Copy log", style="SDK.TButton",
                   command=self._copy).pack(side="left")
        ttk.Button(self.footer, text="Open log folder", style="SDK.TButton",
                   command=self._open_folder).pack(side="left", padx=(6, 0))
        ttk.Button(self.footer, text="Close", style="Close.TButton",
                   command=self.destroy).pack(side="right")

        self.error = tk.Label(self, text="", bg=theme.BG, fg=theme.ERR,
                              font=theme.SUB_FONT, justify="left", anchor="w",
                              wraplength=700)

        # --- log -------------------------------------------------------------
        log_area = tk.Frame(self, bg=theme.BG)
        log_area.pack(fill="both", expand=True)
        self.text = tk.Text(log_area, bg=theme.HDR, fg=theme.ROW_FG,
                            font=theme.LOG_FONT, relief="flat", wrap="none",
                            padx=10, pady=8)
        self.text.pack(side="left", fill="both", expand=True, padx=(16, 0),
                       pady=(6, 4))
        scroll = ttk.Scrollbar(log_area, orient="vertical",
                               style="SDK.Vertical.TScrollbar",
                               command=self.text.yview)
        scroll.pack(side="right", fill="y", pady=(6, 4))
        self.text.configure(yscrollcommand=scroll.set, state="disabled")
        self.text.tag_configure("cmd", foreground=theme.AC_DK, font=theme.HDR_FONT)
        self.text.tag_configure("err", foreground=theme.ERR)
        self.text.tag_configure("ok", foreground=theme.OK)

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        center(self, parent, y_bias=4)
        self.after(50, self._poll)

    # -- queue ---------------------------------------------------------------
    def _poll(self):
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                break
            self._handle(kind, payload)
        if not self.done:
            self.after(50, self._poll)

    def _handle(self, kind, payload):
        if kind == "cmd":
            self.cmd.set(payload)
            self._write("$ " + payload, "cmd")
        elif kind == "line":
            tag = "err" if str(payload).lstrip().lower().startswith(_ERROR_STARTS) else ""
            self._write(payload, tag)
        elif kind == "exit":
            if not payload:
                self._write("exit 0 \u2713", "ok")
        elif kind == "done":
            self.done = True
            self.progress.stop()
            self.progress.pack_forget()
            ok = bool(payload)
            self.status.configure(
                text=" DONE " if ok else " FAILED ",
                bg=theme.OK if ok else theme.ERR)
            if not ok:
                last = next((line for line in reversed(self.lines) if line.strip()), "")
                self.error.configure(text=last or "The command failed.")
                self.error.pack(fill="x", padx=16, pady=(6, 0), before=self.footer)
                self._save_log(last)
            if self.on_done:
                self.on_done(ok)

    def _write(self, line, tag=""):
        self.lines.append(line)
        self.text.configure(state="normal")
        self.text.insert("end", line + "\n", tag or ())
        self.text.see("end")
        self.text.configure(state="disabled")

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append("\n".join(self.lines))

    def _open_folder(self):
        folder = os.path.join(self.repo, "JERICHO", "MODS", "bake",
                              "tools", "sdk", "logs")
        try:
            os.makedirs(folder, exist_ok=True)
            if os.name == "nt":
                os.startfile(folder)  # noqa: S606 - intentional shell open
            else:
                import subprocess
                subprocess.Popen(["xdg-open", folder])
        except OSError:
            pass

    def _save_log(self, reason):
        folder = os.path.join(self.repo, "JERICHO", "MODS", "bake",
                              "tools", "sdk", "logs")
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, self.action.id + ".log"), "w",
                      encoding="utf-8") as handle:
                handle.write("\n".join(self.lines) + f"\n\n# failure: {reason}\n")
        except OSError:
            pass
