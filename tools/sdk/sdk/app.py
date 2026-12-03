"""SdkApp: builds the launcher window from the action registry.

Rows launch their real tools via runner.py. Untick "Run tools for real" in the
right-click menu to preview the exact command instead (skeleton mode).
"""

import glob
import os
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, ttk

from . import __version__
from . import actions as catalog
from . import paths, settings, theme, widgets
from .dialogs import Toast, confirm, message
from .forms import FormDialog, SkeletonDialog
from .logwin import LogWindow
from .registry import SECTIONS, Ctx
from .runner import build_cmd, open_target, start_console, start_gui, start_job

REAL_RUN = True
WINDOW_WIDTH = 340
LIST_HEIGHT = 470       # cap the list so the window stays a sensible size
BROWSE = "Browse\u2026"
ICON_NAMES = ("bank", "export", "bake", "preview", "app",
              "console", "doc", "web", "tool", "folder")
ICONS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "icons"))


class SdkApp(tk.Tk):
    def __init__(self):
        super().__init__()
        theme.init(self)
        widgets.STYLES = widgets.make_styles()

        self.title("BAKE SDK")
        self.resizable(False, False)
        self.configure(bg=theme.BG)

        self.repo = paths.repo_root()
        self.prefs = settings.load(self.repo)
        self.city = tk.StringVar(value=self.prefs["city"] or "CHICAGO")
        self.adv_var = tk.BooleanVar(value=bool(self.prefs["show_advanced"]))
        self.show_advanced = self.adv_var.get()
        self.real_run = REAL_RUN

        self.d2 = paths.d2_levels(self.repo, self.prefs["d2_levels"])
        self.d1 = paths.d1_levels(self.repo, self.prefs["d1_levels"])
        self.banks = list(paths.find_banks(self.repo))
        for label, folder in self._extra_banks():
            if all(folder != known for _, known in self.banks):
                self.banks.append((label, folder))
        self.banks.sort(key=lambda item: item[0].lower())
        self.bank_path = self._restore_bank()
        self.bank_label = self._label_for(self.bank_path)
        self.bank_var = tk.StringVar(value=self.bank_label or "(none)")
        self.real_var = tk.BooleanVar(value=self.real_run)

        self.images = self._load_images()
        self.rows = {}
        self.busy = False
        self._post_success = None
        self._first_fit = True

        self._build_header()
        list_frame, list_inner = widgets.bevel_frame(self, sunken=True)
        list_frame.pack(fill="x", padx=10, pady=(8, 4))
        self.list_canvas = tk.Canvas(list_inner, bg=theme.INSET,
                                     highlightthickness=0,
                                     width=WINDOW_WIDTH - 30, height=LIST_HEIGHT)
        self.list_scroll = ttk.Scrollbar(
            list_inner, orient="vertical", style="SDK.Vertical.TScrollbar",
            command=self.list_canvas.yview)
        self.list_scroll.pack(side="right", fill="y")
        self.list_canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.list_canvas, bg=theme.INSET)
        self.list_canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>",
                       lambda e: self.list_canvas.configure(
                           scrollregion=self.list_canvas.bbox("all")))
        self.list_canvas.bind("<MouseWheel>", self._wheel)
        self._build_rows()
        self._build_footer()
        self._build_menu()
        self._refresh()
        self._fit(center=True)

    # -- assets / state ------------------------------------------------------
    def _load_images(self):
        images = {}
        for name in ICON_NAMES:
            path = os.path.join(ICONS_DIR, name + ".png")
            try:
                images[name] = tk.PhotoImage(master=self, file=path)
            except tk.TclError:
                images[name] = self._fallback_image()
        images[""] = tk.PhotoImage(master=self, width=16, height=16)
        return images

    def _fallback_image(self):
        image = tk.PhotoImage(master=self, width=16, height=16)
        image.put(theme.AC, to=(0, 0, 15, 15))
        return image

    def _extra_banks(self):
        result = []
        for folder in self.prefs.get("extra_banks", []):
            if os.path.isfile(os.path.join(folder, "bank.json")):
                result.append((f"{os.path.basename(folder)} (browsed)", folder))
        return result

    def _restore_bank(self):
        wanted = self.prefs.get("bank", "")
        for label, folder in self.banks:
            if label == wanted or folder == wanted:
                return folder
        return None

    def _label_for(self, folder):
        if not folder:
            return ""
        return next((label for label, path in self.banks if path == folder),
                    os.path.basename(folder) + " (browsed)")

    def _persist(self):
        self.prefs.update({
            "city": self.city.get(),
            "bank": self.bank_label,
            "extra_banks": [p for _, p in self._extra_banks()],
            "show_advanced": bool(self.show_advanced),
            "docs_url": self.prefs.get("docs_url", ""),
            "d2_levels": self.prefs.get("d2_levels", ""),
            "d1_levels": self.prefs.get("d1_levels", ""),
        })
        settings.save(self.repo, self.prefs)

    # -- layout --------------------------------------------------------------
    def _build_header(self):
        # Framed title strip in the Source-SDK manner, but in JERICHO teal.
        band = tk.Frame(self, bg=theme.HDR)
        band.pack(fill="x")
        tk.Label(band, image=self.images.get("app", self.images[""]),
                 bg=theme.HDR).pack(side="left", padx=(12, 8), pady=(7, 6))
        text = tk.Frame(band, bg=theme.HDR)
        text.pack(side="left", pady=(6, 5))
        tk.Label(text, text="BAKE SDK", bg=theme.HDR, fg=theme.TX,
                 font=theme.TITLE_FONT).pack(anchor="w")
        widgets.Chip(band, "v" + __version__, accent=True).pack(side="right",
                                                                 padx=(0, 14))
        widgets.divider(self).pack(fill="x")

    def _build_rows(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.rows.clear()
        for section in SECTIONS:
            entries = [a for a in catalog.REGISTRY
                       if a.section == section and (not a.advanced or self.show_advanced)]
            if not entries:
                continue
            if self.body.winfo_children():
                widgets.divider(self.body).pack(fill="x", padx=12, pady=(2, 0))
            widgets.SectionHeader(self.body, section).pack(fill="x", pady=(1, 0))
            for action in entries:
                row = widgets.LinkRow(
                    self.body, action.label,
                    command=lambda a=action: self._on_action(a),
                    image=self.images.get(action.icon, self.images[""]),
                    style=action.style, tooltip=action.tooltip,
                )
                row.pack(fill="x")
                self.rows[action.id] = row
        self.list_canvas.yview_moveto(0)

    def _wheel(self, event):
        step = -1 if event.delta > 0 else 1
        self.list_canvas.yview_scroll(step, "units")

    def _build_footer(self):
        foot_frame, strip = widgets.bevel_frame(self, sunken=True,
                                               inner_bg=theme.HDR)
        foot_frame.pack(fill="x", padx=10, pady=(0, 8))
        strip.columnconfigure(1, weight=1)

        tk.Label(strip, text="Current bank", bg=theme.HDR, fg=theme.MU,
                 font=theme.LABEL_FONT, anchor="w").grid(row=0, column=0,
                 sticky="w", pady=(1, 0))
        labels = [label for label, _ in self.banks] + [BROWSE]
        self.bank_combo = ttk.Combobox(strip, textvariable=self.bank_var,
                                       state="readonly", width=17, values=labels)
        self.bank_combo.grid(row=0, column=1, sticky="e", pady=(1, 0), padx=(0, 8))
        self.bank_combo.set(self.bank_label or "(none)")
        self.bank_combo.bind("<<ComboboxSelected>>", lambda e: self._bank_selected())

        ttk.Button(strip, text="Close", style="Close.TButton",
                   command=self.destroy).grid(row=0, column=2, sticky="e", pady=(1, 0))

    def _build_menu(self):
        menu = tk.Menu(self, tearoff=0, bg=theme.HDR, fg=theme.TX,
                       activebackground=theme.CARD, activeforeground=theme.TX,
                       selectcolor=theme.AC)
        menu.add_checkbutton(label="Show advanced tools", variable=self.adv_var,
                             command=self._toggle_advanced)
        menu.add_checkbutton(label="Run tools for real", variable=self.real_var,
                             command=self._toggle_real)  # on by default
        menu.add_separator()
        menu.add_command(label="Reload banks", command=self._reload_banks)
        self.menu = menu
        self.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

    def _fit(self, center=False):
        self.update_idletasks()
        width = max(WINDOW_WIDTH, self.winfo_reqwidth())
        height = self.winfo_reqheight()
        if center and self._first_fit:
            x = (self.winfo_screenwidth() - width) // 2
            y = max(0, (self.winfo_screenheight() - height) // 3)
            self.geometry(f"{width}x{height}+{x}+{y}")
            self._first_fit = False
        else:
            self.geometry(f"{width}x{height}")

    # -- enabling ------------------------------------------------------------
    def _disabled_reason(self, action):
        if self.busy and action.kind == "job":
            return "A job is already running"
        if "bank" in action.needs and not self.bank_path:
            return "Pick a bank in Current bank first"
        if "d2_levels" in action.needs and not self.d2:
            return f"Driver 2 LEVELS not found (looked in {self.repo}\\DRIVER2\\LEVELS)"
        if "d1_levels" in action.needs and not self.d1:
            return f"Driver 1 LEVELS not found (looked in {self.repo}\\DRIVER\\LEVELS)"
        if "docs_url" in action.needs and not self.prefs.get("docs_url"):
            return "Set docs_url in JERICHO/CONFIG/bake_sdk.json"
        if action.id in ("bake-bank", "playtest-bank", "bank-wizard") and os.name != "nt":
            return "Bank .bat scripts are Windows-only (TODO-5)"
        return ""

    def _refresh(self):
        for action in catalog.REGISTRY:
            row = self.rows.get(action.id)
            if row:
                reason = self._disabled_reason(action)
                row.set_enabled(not reason, reason)

    def _ctx(self):
        return Ctx(
            repo=self.repo, python=sys.executable,
            tools_car=os.path.join(self.repo, *catalog.T.split("/")),
            d2_levels=self.d2, d1_levels=self.d1,
            city=self.city.get(), bank=self.bank_path,
            docs_url=self.prefs.get("docs_url", ""),
        )

    # -- events --------------------------------------------------------------
    def _toggle_advanced(self):
        self.show_advanced = self.adv_var.get()
        self._build_rows()
        self._refresh()
        self._persist()
        self._fit()

    def _toggle_real(self):
        self.real_run = bool(self.real_var.get())

    def _reload_banks(self):
        self.banks = list(paths.find_banks(self.repo)) + self._extra_banks()
        self.banks.sort(key=lambda item: item[0].lower())
        self.bank_path = self._restore_bank()
        self.bank_label = self._label_for(self.bank_path)
        self.bank_combo.configure(values=[label for label, _ in self.banks] + [BROWSE])
        self.bank_combo.set(self.bank_label or "(none)")
        self._refresh()

    def _bank_selected(self):
        label = self.bank_var.get()
        if label == BROWSE:
            folder = filedialog.askdirectory(title="Choose a folder containing bank.json")
            if not folder:
                self._restore_bank_display()
                return
            if not os.path.isfile(os.path.join(folder, "bank.json")):
                message(self, "Browse for bank", "That folder has no bank.json.",
                        kind="error")
                self._restore_bank_display()
                return
            folder = os.path.abspath(folder)
            self.bank_path = folder
            self.bank_label = f"{os.path.basename(folder)} (browsed)"
            if all(folder != path for _, path in self.banks):
                self.banks.append((self.bank_label, folder))
                self.bank_combo.configure(values=[l for l, _ in self.banks] + [BROWSE])
        else:
            self.bank_path = next((path for l, path in self.banks if l == label), None)
            self.bank_label = label if self.bank_path else ""
        self.bank_combo.set(self.bank_label or "(none)")
        self._persist()
        self._refresh()

    def _restore_bank_display(self):
        self.bank_combo.set(self.bank_label or "(none)")

    def _on_action(self, action):
        if not self._enabled_for(action):
            return
        if action.confirm and not confirm(
                self, action.label.rstrip("\u2026"), action.confirm,
                self.images.get(action.icon, self.images[""])):
            return
        values = None
        if action.fields:
            initial = {field.key: field.default for field in action.fields}
            if "city" in initial:
                initial["city"] = self.city.get()
            extra = {}
            if action.id == "export-city" and self.d1:
                extra["city"] = tuple(
                    os.path.basename(p).rsplit(".", 1)[0]
                    for p in sorted(glob.glob(os.path.join(self.d1, "*.LEV"))))
            dialog = FormDialog(self, action.label.rstrip("\u2026"),
                                action.fields, initial,
                                self.images.get(action.icon, self.images[""]), extra)
            values = dialog.show()
            if values is None:
                return
        try:
            commands = build_cmd(self._ctx(), action, values)
        except Exception as exc:  # defensive: the window must never close on error
            message(self, action.label.rstrip("\u2026"), str(exc), kind="error")
            return
        if not commands:
            message(self, action.label.rstrip("\u2026"),
                    "This tool has no command configured yet.", kind="error")
            return
        if self.real_run:
            self._execute(action, commands, values)
        else:
            shown = [subprocess.list2cmdline(cmd) for cmd in commands]
            SkeletonDialog(self, action, shown, values,
                           self.images.get(action.icon, self.images[""])).show()

    def _enabled_for(self, action):
        return not self._disabled_reason(action)

    def _execute(self, action, commands, values=None):
        icon = self.images.get(action.icon, self.images[""])
        title = action.label.rstrip("\u2026")
        try:
            if action.kind == "job":
                if self.busy:
                    return
                self.busy = True
                self._post_success = self._bank_refresh_callback(action, values)
                self._refresh()
                log = LogWindow(self, action, self.repo, icon, self._job_done)
                start_job(commands, self.repo, log.q)
            elif action.kind == "gui":
                start_gui(commands[0], self.repo)
                Toast(self, "Launched", title, icon)
            elif action.kind == "console":
                if len(commands) > 1:
                    # e.g. generate a bank's missing .bat files as a job, then
                    # open the real console tool once that prep step succeeds.
                    self.busy = True
                    self._refresh()
                    log = LogWindow(self, action, self.repo, icon, self._job_done)
                    log.status.configure(text=" PREPARING ")
                    self._post_success = lambda: start_console(commands[-1], self.repo)
                    start_job(commands[:-1], self.repo, log.q)
                else:
                    start_console(commands[0], self.repo)
                    Toast(self, "Launched in console", title, icon)
            else:
                open_target(commands[0][0], action.kind)
                Toast(self, "Opened", title, icon)
        except OSError as exc:
            message(self, title, str(exc), kind="error")
            self.busy = False
            self._post_success = None
            self._refresh()

    def _bank_refresh_callback(self, action, values):
        """Re-scan banks after a creating job, then select what it produced."""
        car = os.path.join(self.repo, *catalog.T.split("/"))
        if action.id == "new-bank" and values:
            name = str(values.get("name", "")).upper()
            folder = values.get("out") or os.path.join(car, "out", "basebank", name)
        elif action.id == "export-city" and values:
            if str(values.get("city", "")).upper() == "ALL":
                folder = ""      # several banks; just re-scan
            else:
                out = values.get("out") or os.path.join(car, "out", "exportd2")
                folder = os.path.join(out, str(values.get("city", "")).upper(), "bank")
        else:
            return None

        def callback():
            self._reload_banks()
            if not folder or not os.path.isfile(os.path.join(folder, "bank.json")):
                return
            wanted = os.path.normcase(os.path.abspath(folder))
            match = next((label for label, path in self.banks
                          if os.path.normcase(path) == wanted), None)
            if match:
                self.bank_path = folder
                self.bank_label = match
                self.bank_var.set(match)
                self._persist()
                self._refresh()

        return callback

    def _job_done(self, ok):
        self.after(0, lambda: self._end_job(bool(ok)))

    def _end_job(self, ok):
        self.busy = False
        self._refresh()
        callback, self._post_success = self._post_success, None
        if ok and callback:
            try:
                callback()
            except OSError as exc:
                message(self, "Launch error", str(exc), kind="error")


def main():
    app = SdkApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
