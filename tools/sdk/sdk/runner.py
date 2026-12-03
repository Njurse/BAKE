"""Subprocess launching and output streaming. No tkinter.

build_cmd is a pure function (no I/O beyond os.path checks) so it is unit
tested headlessly. The start_* functions never touch Tk: the LogWindow polls
the queue with after(50, ...).
"""

import glob
import os
import queue
import subprocess
import sys
import threading
import webbrowser
from types import SimpleNamespace

NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
IS_WIN = os.name == "nt"


def join(repo, rel):
    return os.path.join(repo, *rel.split("/"))


def values_for(action, values=None):
    """Fill form defaults, then overlay supplied values (dict or namespace)."""
    ns = SimpleNamespace(**{f.key: f.default for f in action.fields})
    if values:
        items = values if isinstance(values, dict) else vars(values)
        for key, value in items.items():
            setattr(ns, key, value)
    return ns


def lev_path(ctx, city):
    """Resolve a D2 city name to its .LEV, falling back to D1 city files."""
    if ctx.d2_levels:
        direct = os.path.join(ctx.d2_levels, city.upper() + ".LEV")
        if os.path.isfile(direct):
            return direct
    if ctx.d1_levels:
        for candidate in glob.glob(os.path.join(ctx.d1_levels, "*.LEV")):
            if os.path.basename(candidate).upper().startswith(city.upper()):
                return candidate
    base = ctx.d2_levels or ""
    return os.path.join(base, city.upper() + ".LEV")


def _with_bank_scripts(bank, bat, py, car):
    """Generate a bank's .bat files first if they are missing, then run one."""
    commands = []
    if bank and not os.path.isfile(bat):
        commands.append([py, join(car, "make_write_scripts.py"),
                         os.path.join(bank, "bank.json")])
    launch = (["cmd", "/c", bat] if IS_WIN
              else ["bash", os.path.join(bank or "", os.path.basename(bat).replace(".bat", ".sh"))])
    commands.append(launch)
    return commands


def build_cmd(ctx, action, values=None):
    """Return a list of argv lists. Pure; unit-tested."""
    v = values_for(action, values)
    py, repo, car, bank = ctx.python, ctx.repo, ctx.tools_car, ctx.bank
    aid = action.id

    # --- multi-command utilities ---------------------------------------------
    if aid == "selftest":
        return [
            [py, join(car, "exportd2.py"), "--selftest"],
            [py, join(car, "pages1.py"), "--selftest"],
            [py, join(car, "cosmetics1.py"), "--selftest"],
        ]
    if aid == "pytest-car":
        return [[py, "-m", "pytest", "JERICHO/MODS/bake/tools/car", "-q"]]

    # --- bank scripts that live inside the selected bank --------------------
    if aid == "bake-bank" and bank:
        return _with_bank_scripts(bank, os.path.join(bank, "rebake.bat"), py, car)
    if aid == "playtest-bank" and bank:
        return _with_bank_scripts(bank, os.path.join(bank, "playtest.bat"), py, car)
    if aid == "bank-wizard":
        bat = os.path.join(bank, "wizard.bat") if bank else join(car, "make_wizard.bat")
        return _with_bank_scripts(bank, bat, py, car)

    # --- Driver 1 batch launcher --------------------------------------------
    if aid in ("bake-d1", "bake-d1-portraits"):
        if IS_WIN:
            argv = ["cmd", "/c", join(repo, "BAKE_D1_CARS.bat")]
            if aid == "bake-d1-portraits":
                argv.append("--portraits-only")
            return [argv]
        argv = ["bash", join(repo, "BAKE_D1_CARS.sh")]
        if aid == "bake-d1-portraits":
            argv.append("--portraits-only")
        return [argv]

    # --- generic path --------------------------------------------------------
    if action.target:
        target = action.target(ctx) if callable(action.target) else action.target
        return [[target]] if target else []
    if action.script:
        script = (action.script if os.path.isabs(action.script)
                  else join(repo, action.script))
        args = action.argv(ctx, v) if action.argv else []
        if args and isinstance(args[0], (list, tuple)):
            commands = [[py, script, *list(part)] for part in args]
        else:
            commands = [[py, script, *args]]
        if action.kind == "console" and script.lower().endswith(".bat"):
            return [["cmd", "/c", cmd[2], *cmd[3:]] if IS_WIN
                    else ["bash", cmd[2].replace(".bat", ".sh"), *cmd[3:]]
                    for cmd in commands]
        return commands
    return []


def start_job(cmds, cwd, out_q):
    """Run argv lists in turn on worker thread; never touch Tk in here."""
    def work():
        for argv in cmds:
            try:
                proc = subprocess.Popen(
                    argv, cwd=cwd, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                    errors="replace", bufsize=1, creationflags=NO_WINDOW,
                    env={**os.environ, "PYTHONUNBUFFERED": "1"},
                )
            except OSError as exc:
                out_q.put(("line", f"Could not start: {exc}"))
                out_q.put(("done", False))
                return
            out_q.put(("cmd", subprocess.list2cmdline(argv)))
            for line in proc.stdout:
                out_q.put(("line", line.rstrip("\n")))
            code = proc.wait()
            out_q.put(("exit", code))
            if code != 0:
                out_q.put(("done", False))
                return
        out_q.put(("done", True))

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


def start_gui(argv, cwd):
    return subprocess.Popen(argv, cwd=cwd, creationflags=NO_WINDOW)


def start_console(argv, cwd):
    return subprocess.Popen(argv, cwd=cwd, creationflags=NEW_CONSOLE)


def open_target(path_or_url, kind):
    if kind == "url":
        webbrowser.open(path_or_url)
    elif IS_WIN:
        os.startfile(path_or_url)  # noqa: S606 - intentional Windows shell open
    else:
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, path_or_url])
