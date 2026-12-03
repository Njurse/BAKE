# BAKE SDK — implementation guide for a coding LLM

You are building **BAKE SDK**: a small, fixed-size tkinter window that is the
one place a modder opens to reach every BAKE tool. It is modelled on Valve's
Source SDK launcher: grouped, icon-labelled link rows under uppercase section
headers, two dropdowns at the bottom, and a Close button.

This guide is written so a smaller model can implement it task by task. Follow
the tasks in order, run each acceptance check, and do not move on until it
passes. **Do not reimplement any BAKE logic.** Every menu row runs an existing
script with arguments. If a row needs something no script offers, leave it out
and add it to the TODO list at the end of this file.

All paths below are relative to the JERICHO repo root
(`C:\Users\Jaret\Documents\Projects\JERICHO`). `T` means
`JERICHO/MODS/bake/tools/car`.

---

## 1. What the window looks like

```
┌ BAKE SDK ─────────────────────────── ✕ ┐
│  CAR BANKS                               │
│  ▣ Create a New Car Bank…                │
│  ▣ Export a City's Cars…                 │
│  ▣ Bake Current Bank                     │
│  ▣ Preview Current Bank                  │
│  ▣ Playtest Current Bank                 │
│  ▣ Open Bank Wizard (console)            │
│  DRIVER 1                                │
│  ▣ Bake All Driver 1 Cars                │
│  ▣ Rebuild Driver 1 Portraits Only       │
│  APPLICATIONS                            │
│  ▣ Car Portrait Maker                    │
│  ▣ Handling Inspector (Driver 1 PS1)     │
│  ▣ Pedestrian Wizard (console)           │
│  ▣ JERICHO Game Setup                    │
│  DOCUMENTATION                           │
│  ▣ BAKE Documentation Site               │
│  ▣ Car Bank Format (bank-schema.md)      │
│  ▣ Car Bake Guide (CAR_BAKE.md)          │
│  UTILITIES                               │
│  ▣ Check Python Dependencies             │
│  ▣ Run BAKE Self-Tests                   │
│  ▣ Open Current Bank Folder              │
│  LINKS                                   │
│  ▣ JERICHO on GitHub                     │
│ ──────────────────────────────────────── │
│  Source city:  [ CHICAGO            ▾ ]  │
│  Current bank: [ FIREBIRD (betacars)▾ ]  │
│                              [ Close ]   │
└──────────────────────────────────────────┘
```

Rules that make it feel like the reference:

* **Fixed size.** `resizable(False, False)`. Width 320 px. Height is whatever
  the rows need: call `update_idletasks()` after building, then set
  `geometry()` from `winfo_reqwidth/reqheight`.
* **Rows are links, not buttons.** A row is a `tk.Label` with a 16×16 icon on
  the left (`compound="left"`), no border. Single click runs it (as in the
  reference). On hover the row background lightens and the text turns white.
  The cursor becomes `hand2`.
* **Section headers** are small, bold, uppercase, muted text with an indent
  smaller than the rows' indent.
* **Bottom strip**: a 1 px separator line, two label + `ttk.Combobox` pairs,
  then a right-aligned Close button.
* **Advanced rows** (see §4) are hidden by default and shown by a
  "Show advanced tools" toggle in the window's right-click menu. This keeps the
  main window to the size of the reference.
* Disabled rows (for example "Bake Current Bank" when no bank is selected) are
  drawn in the disabled colour and ignore clicks. Their tooltip says why.

### Colours and fonts

Reuse the JERICHO Setup palette from `tools/jericho_setup/gui.py` so the two
windows look like one product. Copy these values; do not import that module
(it pulls in customtkinter, and the SDK must run on plain tkinter).

```python
# sdk/theme.py
BG      = "#1b2024"   # window background
CARD    = "#252c32"   # row hover background
LINE    = "#3a434b"   # separators, combobox border
HDR     = "#12161a"   # log window background
TX      = "#ffffff"   # hovered row text, headings
ROW_FG  = "#d6dde2"   # normal row text
MU      = "#a3adb5"   # section headers, labels
DIS     = "#5f6a72"   # disabled row text
AC      = "#00b3a4"   # accent (focus ring, Close button hover, links)
AC_DK   = "#00877d"
ERR     = "#e8615a"
OK      = "#4cd9a0"
```

Fonts: `Segoe UI` 9 for rows and labels, `Segoe UI` 8 bold for section headers,
`Consolas` 9 for the log window. Fall back to tkinter's default family when a
font is missing (check `tkinter.font.families()`), the same way
`jericho_setup/gui.py` picks `Bahnschrift` or falls back.

ttk widgets (Combobox, Button, Scrollbar) use the `clam` theme so they can be
recoloured:

```python
style = ttk.Style(root)
style.theme_use("clam")
style.configure("TCombobox", fieldbackground=CARD, background=CARD,
                foreground=TX, arrowcolor=MU, bordercolor=LINE,
                lightcolor=LINE, darkcolor=LINE)
style.map("TCombobox", fieldbackground=[("readonly", CARD)],
          foreground=[("readonly", TX)])
root.option_add("*TCombobox*Listbox.background", CARD)
root.option_add("*TCombobox*Listbox.foreground", TX)
root.option_add("*TCombobox*Listbox.selectBackground", AC_DK)
style.configure("Close.TButton", background=CARD, foreground=TX,
                bordercolor=LINE, padding=(14, 3))
style.map("Close.TButton", background=[("active", AC_DK)])
```

### Icons

Tk 8.6 reads PNG natively, so icons are 16×16 PNGs in `tools/sdk/icons/`,
loaded with `tk.PhotoImage(file=...)`. Do not hand-draw binary assets: write
`tools/sdk/make_icons.py`, which uses Pillow (already a BAKE dependency, see
`JERICHO/MODS/bake/tools/require_deps.py`) to draw simple glyphs and save them.
One icon per **kind** of row is enough:

| icon file | used for | glyph |
|---|---|---|
| `bank.png` | car bank actions | teal rounded square with a white car silhouette (two rectangles + two dots) |
| `export.png` | export actions | arrow out of a box |
| `bake.png` | bake / build actions | flame or gear |
| `preview.png` | preview / playtest | play triangle |
| `app.png` | GUI applications | window outline |
| `console.png` | console wizards | `>_` |
| `doc.png` | local docs | page with folded corner |
| `web.png` | URLs | globe (circle + two arcs) |
| `tool.png` | utilities | wrench |
| `folder.png` | open folder | folder |

Keep a reference to every `PhotoImage` (store them in a dict on the app);
tkinter drops images that are only referenced by a widget. If a PNG is
missing, fall back to a 16×16 `PhotoImage` filled with the accent colour so
the layout never shifts.

---

## 2. What already exists (ground truth)

Every action below maps to one of these. The argument lists are taken from the
scripts' `argparse` definitions; re-read the script before wiring a new flag.

### Car banks (`T` = `JERICHO/MODS/bake/tools/car`)

| script | purpose | arguments the SDK uses |
|---|---|---|
| `T/make_new_bank.py` | scaffold a one-car Driver 2 bank (`bank.json`, `NAME.LEV/.LCF`, `cars/`, `build/`, `cities.ini` snippet, and `rebake.bat`/`playtest.bat`/`preview.bat`/`wizard.bat`) | `--name NAME` (letters, digits, `_`; upper-cased), `--city CHICAGO\|HAVANA\|VEGAS\|RIO` or `--lev FILE`, `--model N` (default 1), `--slot N` (default 1; slot 0 means "no car"), `--out DIR` (default `T/out/basebank/<NAME>`), `--city-index N`, `--game-data DIR`, `--mod-id ID`, `--force` |
| `T/exportd2.py` | export one city's (or every city's) cars to an editable package **and** a carhacks-loadable bank. Works on Driver 2 and Driver 1 `.LEV` | positional `path` (a `.LEV` or a `LEVELS` folder), `-o DIR`, `--all`, `--no-bank`, `--obj-scale F`, `--donor-levels DIR`, `--bank-per-car`, `--rebuild-bank EXPORT_JSON --order ORDER_JSON`, `--selftest` |
| `T/carbank_bake.py` | bake an edited `bank.json` back into a `.LEV` | positional `bank`, `-o DIR`, `--check`, `--dry-run`, `--audit`, `--scale`, flip flags |
| `T/carbank_export.py` | write a baked bank to the editable layout in `bank-schema.md` | positional `bank` (`.LEV` or `bank.json`), `-o DIR`, `--declare` |
| `T/carbank_import.py` | read an edited OBJ back to geom JSON | positional `obj`, `-o FILE` |
| `T/register_city.py` | add/refresh a `city_N` row in `JERICHO/CONFIG/cities.ini` | **positional, parsed from `sys.argv` by hand**: `NAME LEV EXEDIR [--use MODEL] [--force-slot MODEL]` |
| `T/make_write_scripts.py` | (re)write a bank's `rebake.bat`, `playtest.bat`, `preview.bat`, `wizard.bat` from the templates | positional `bank` (`bank.json`), `--force` |
| `T/preview_car.py` | rotating in-window preview of a bank's authoring art (OpenGL, needs `pygame-ce` + `PyOpenGL`) | positional `bank` (`bank.json` or bank dir), `--car ID`, `--variant clean\|damaged\|low` |
| `T/rebuild_damaged.py` | realign a car's damaged OBJ with its edited clean OBJ | positional `bank`, `--check`, `--all`, `--car ID` |
| `T/carbank_page.py` | bake one 256×256 atlas into a bank texture page | positional `image`, `--set N`, `--bank DIR` |
| `T/carbank_palette.py` | bake `palette.json` into the bank's palette source | positional `source`, `-o FILE`, `--check` |
| `T/make_wizard.bat` | the existing console menu: new bank / manage bank / export city | none (interactive) |
| `<bank>/wizard.bat`, `rebake.bat`, `playtest.bat`, `preview.bat` | per-bank scripts generated by `make_write_scripts.py` from `T/template_*.bat` | `rebake.bat [plain\|flipy\|full\|winding\|normals\|flipfull]` |

`T/make_wizard.bat` and `T/template_wizard.bat` are **the menu this window
replaces**. Their options are the minimum feature set. Read both before you
start.

### Driver 1

| script | purpose | arguments |
|---|---|---|
| `BAKE_D1_CARS.bat` (repo root) | full player bake: peds, Vegas MP maps, seven D1 cities, BETAMIAMI, cosmetics, sounds, portraits. Writes `JERICHO/MODS/carhacks/D1CARS/` and `JERICHO/CONFIG/rebake.result` | none, or `--portraits-only`. Ends in `pause`, so it must run in its own console |
| `tools/d1city_register.py` | register BETAMIAMI in `cities.ini` | `--install ROOT`, `--name` |
| `d1_portraits.py` (repo root) | pack D1 car-select portraits | subcommand `pack --carhacks DIR --out DIR` |
| `T/pc_export_all.py` | export every Driver 1 PC car from a level | positional `level`, `-o DIR`, `--d3d FILE` |

### Applications (already GUIs)

| script | notes |
|---|---|
| `T/applications/bake_portrait_helper.py` | Tk car-portrait maker. Needs Pillow + numpy |
| `T/applications/d1_handling_extractor.py` | Tk handling inspector, Driver 1 PS1 |
| `T/applications/dpc_handling_extractor.py` | Tk handling inspector, Driver 1 PC |
| `T/applications/handling_data.py` | no-arg run asks for files with dialogs and exports both games' handling |
| `T/driveby.py` | live window, one pool car with engine sound |
| `JERICHO/MODS/bake/tools/ped/jmpped_wizard.py` | console wizard for the pedestrian project |
| `jericho_setup.py` (repo root) | JERICHO game setup; `SETUP_JERICHO.bat` is its launcher |

### Pedestrians (`JERICHO/MODS/bake/tools/ped`)

`jmpped.py` has subcommands `status`, `extract`, `import`, `bake`, `preview`,
`textured`, `add-character`, `sync-source`, `rebuild-all`, `migrate`.
Expose `status`, `bake` and `preview` as advanced rows; everything else stays
in `jmpped_wizard.py`.

### Utilities

| script | purpose |
|---|---|
| `JERICHO/MODS/bake/tools/require_deps.py --check` | report missing Python packages without installing |
| `T/exportd2.py --selftest`, `T/pages1.py --selftest`, `T/cosmetics1.py --selftest` | self-tests that need no game data |
| `python -m pytest JERICHO/MODS/bake/tools/car -q` | the car suite's tests (`T/test_*.py`) |

### Documentation (local)

`JERICHO/MODS/bake/README.md`, `JERICHO/MODS/bake/tools/car/README.md`,
`T/bank-schema.md`, `JERICHO/MODS/bake/docs/CAR_BAKE.md`, `DRIVER1.md`,
`SOUNDS.md`, `PEDESTRIAN-AUTHORING.md`, `POLY_AND_TRANSPARENCY.md`,
`SPOOFED_CITIES.md`, `T/applications/README.md`,
`JERICHO/MODS/bake/tools/ped/README.md`.

### Where things live on disk

* Driver 2 levels: `DRIVER2/LEVELS` at the repo root (what `BAKE_D1_CARS.bat`
  uses), else `src_rebuild/bin/Release_dev/DRIVER2/LEVELS` (what
  `make_new_bank.py` uses by default). The SDK resolves the folder once and
  always passes it explicitly (`--game-data` / `--lev`).
* Driver 1 levels: `DRIVER/LEVELS`. Euro Demo 43: `EURO43/LEVELS`.
  `DRIVER`, `DRIVER2` and `EURO43` may be symlinks or junctions; use
  `os.path.isdir`, never `os.listdir` on the parent to find them.
* Banks: any folder holding `bank.json`. Known roots:
  `T/out/basebank/*/`, `T/out/exportd2/*/bank/`, and
  `JERICHO/MODS/*/banks/*/` (today: `civviecops/banks/CIVICOPS`,
  `civviecops/banks/COPSNRBRS`, `hallgarthcars/banks/hallgarth`).
* Config: `JERICHO/CONFIG/` (`cities.ini`, `modlist.ini`, `rebake.result`).
  The SDK stores its own settings in `JERICHO/CONFIG/bake_sdk.json`, the same
  pattern as `setup_gui.json`.

---

## 3. Module layout

Put the SDK beside the tools it drives, so it ships with the bake module:

```
JERICHO/MODS/bake/tools/sdk/
  bake_sdk.py          entry point: python bake_sdk.py
  sdk/
    __init__.py        __version__ = "0.1.0"
    paths.py           repo root, game data and bank discovery (no tkinter)
    registry.py        Action dataclass, REGISTRY list, validate()  (no tkinter)
    actions.py         every Action definition                      (no tkinter)
    runner.py          subprocess launching + output streaming      (no tkinter)
    settings.py        load/save JERICHO/CONFIG/bake_sdk.json       (no tkinter)
    theme.py           colours, fonts, ttk style setup
    widgets.py         LinkRow, SectionHeader, Tooltip
    forms.py           FormDialog (generic) used by "…" actions
    logwin.py          LogWindow: streams a running job's output
    app.py             SdkApp: builds the window from REGISTRY
  icons/*.png          generated by make_icons.py
  make_icons.py
  test_sdk.py          headless tests (no display needed)
BAKE_SDK.bat           repo root launcher (see Task 9)
```

The split matters: `paths`, `registry`, `actions`, `runner` and `settings`
never import tkinter, so `test_sdk.py` can test them headless in CI.

---

## 4. The action registry

Every row is data. Adding a tool means adding one `Action` to `actions.py`;
no widget code changes.

```python
# sdk/registry.py
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

SECTIONS = ("CAR BANKS", "DRIVER 1", "APPLICATIONS", "PEDESTRIANS",
            "DOCUMENTATION", "UTILITIES", "LINKS")

# kind decides how runner.py starts it:
#   "job"      python script, output streamed into a LogWindow, exit code checked
#   "gui"      python script that opens its own window; started detached
#   "console"  .bat or interactive python; started in a new console window
#   "url"      opened with webbrowser.open
#   "open"     a file or folder opened with os.startfile
KINDS = ("job", "gui", "console", "url", "open")

@dataclass(frozen=True)
class Field:
    key: str                     # name passed to argv()
    label: str
    kind: str = "text"           # text | int | choice | file | dir
    default: object = ""
    choices: Sequence[str] = ()
    required: bool = True
    help: str = ""

@dataclass(frozen=True)
class Action:
    id: str                       # unique, kebab-case
    section: str                  # one of SECTIONS
    label: str                    # row text; end with "…" when it opens a form
    icon: str                     # icon file stem, e.g. "bank"
    kind: str                     # one of KINDS
    script: Optional[str] = None  # repo-relative path; validated to exist
    argv: Optional[Callable] = None   # (ctx, values) -> list[str] of arguments
    target: Optional[Callable] = None # (ctx) -> str, for url/open kinds
    fields: Sequence[Field] = ()  # non-empty -> FormDialog before running
    needs: Sequence[str] = ()     # "bank", "d2_levels", "d1_levels"
    advanced: bool = False
    confirm: str = ""             # non-empty -> askokcancel before running
    tooltip: str = ""

def validate(actions, repo_root):
    """Return a list of problems: duplicate ids, unknown section/kind/icon,
    missing script files. Empty list means OK."""
```

`ctx` is a small read-only object built by `app.py` at click time:

```python
@dataclass(frozen=True)
class Ctx:
    repo: str              # absolute repo root
    python: str            # sys.executable
    tools_car: str         # absolute T
    d2_levels: Optional[str]
    d1_levels: Optional[str]
    city: str              # Source city dropdown value, e.g. "CHICAGO"
    bank: Optional[str]    # absolute folder holding bank.json, or None
    exedir: Optional[str]  # game exe dir for register_city, see TODO-3
```

### Action definitions to write

Write exactly these first (`T` = `JERICHO/MODS/bake/tools/car`). Paths in
`script` are repo-relative with forward slashes; `runner.py` joins them.

**CAR BANKS**

1. `new-bank` — "Create a New Car Bank…", icon `bank`, kind `job`,
   script `T/make_new_bank.py`, needs `d2_levels`. Fields:
   `name` (text, required, help "letters, digits, underscore"),
   `city` (choice CHICAGO/HAVANA/VEGAS/RIO, default = ctx.city),
   `model` (int, default 1), `slot` (int, default 1, help "0 means no car"),
   `out` (dir, optional, help "blank = tools/car/out/basebank/NAME").
   argv: `["--name", v.name, "--city", v.city, "--model", str(v.model),
   "--slot", str(v.slot), "--game-data", ctx.d2_levels]` plus
   `["--out", v.out]` when given. On success: re-scan banks, select the new
   one (its folder is `v.out` or `T/out/basebank/<NAME upper>`).
2. `export-city` — "Export a City's Cars…", icon `export`, kind `job`,
   script `T/exportd2.py`. Fields: `city` (choice: the four D2 cities, plus
   `ALL`, plus the D1 cities found in `d1_levels` if present),
   `out` (dir, default `T/out/exportd2`), `bank` (choice "yes"/"no",
   default "yes"). argv: the city's `.LEV` path (or the levels folder plus
   `--all` for ALL), `-o out`, plus `--no-bank` when bank is "no". On
   success: re-scan banks (each exported city's bank lands in
   `out/<CITY>/bank/`).
3. `bake-bank` — "Bake Current Bank", icon `bake`, kind `console`,
   needs `bank`. Runs `<bank>/rebake.bat`. If it is missing, first run
   `T/make_write_scripts.py <bank>/bank.json` as a job, then the bat.
   (rebake.bat installs, registers and previews; it is the canonical
   path, so do not call `carbank_bake.py` directly here.)
4. `preview-bank` — "Preview Current Bank", icon `preview`, kind `gui`,
   needs `bank`, script `T/preview_car.py`, argv `[ctx.bank]`.
5. `playtest-bank` — "Playtest Current Bank", icon `preview`,
   kind `console`, needs `bank`, runs `<bank>/playtest.bat`.
6. `bank-wizard` — "Open Bank Wizard (console)", icon `console`,
   kind `console`. With a bank selected run `<bank>/wizard.bat`, otherwise
   `T/make_wizard.bat`.
7. Advanced: `check-bank` "Check Current Bank" (job,
   `T/carbank_bake.py <bank>/bank.json --check`), `export-editable`
   "Export Bank to Editable Files" (job, `T/carbank_export.py
   <bank>/<NAME>.LEV -o <bank>/work`; NAME is the `.LEV` beside `bank.json`),
   `refresh-scripts` "Refresh Bank Scripts" (job,
   `T/make_write_scripts.py <bank>/bank.json --force`),
   `check-damaged` "Check Damaged Models" (job,
   `T/rebuild_damaged.py <bank> --check`),
   `check-palette` "Check Bank Palette" (job,
   `T/carbank_palette.py <bank>/bank.json --check`).

**DRIVER 1**

8. `bake-d1` — "Bake All Driver 1 Cars", icon `bake`, kind `console`,
   `BAKE_D1_CARS.bat`, confirm "This rebuilds JERICHO\MODS\carhacks\D1CARS
   from your Driver 1 data. Continue?".
9. `bake-d1-portraits` — "Rebuild Driver 1 Portraits Only", kind `console`,
   `BAKE_D1_CARS.bat --portraits-only`.
10. Advanced: `export-d1pc` "Export Driver 1 PC Cars…" (job,
    `T/pc_export_all.py LEVEL -o OUT`, fields `level` file and `out` dir).

**APPLICATIONS** (all kind `gui`, icon `app`, no arguments)

11. `portrait-maker` — "Car Portrait Maker",
    `T/applications/bake_portrait_helper.py`.
12. `handling-d1` — "Handling Inspector (Driver 1 PS1)",
    `T/applications/d1_handling_extractor.py`.
13. `handling-dpc` — "Handling Inspector (Driver 1 PC)",
    `T/applications/dpc_handling_extractor.py`, advanced.
14. `handling-export` — "Export Handling Tables", advanced,
    `T/applications/handling_data.py` (asks for files itself).
15. `driveby` — "Drive-by Preview", advanced, `T/driveby.py`.
16. `jericho-setup` — "JERICHO Game Setup", `jericho_setup.py`, kind
    `console` (it falls back to a text prompt when customtkinter is missing).

**PEDESTRIANS**

17. `ped-wizard` — "Pedestrian Wizard (console)", kind `console`, icon
    `console`, `JERICHO/MODS/bake/tools/ped/jmpped_wizard.py`.
18. Advanced: `ped-status`, `ped-bake`, `ped-preview` — jobs running
    `JERICHO/MODS/bake/tools/ped/jmpped.py status|bake|preview`.

**DOCUMENTATION** (kind `open`, icon `doc`, except the site)

19. `docs-site` — "BAKE Documentation Site", kind `url`, icon `web`,
    target = `settings["docs_url"]`. Disabled with tooltip "Set docs_url in
    JERICHO/CONFIG/bake_sdk.json" until it is set (see TODO-1).
20. `doc-bank-schema` — "Car Bank Format", `T/bank-schema.md`.
21. `doc-car-bake` — "Car Bake Guide", `JERICHO/MODS/bake/docs/CAR_BAKE.md`.
22. `doc-car-tools` — "Car Tools Reference", `T/README.md`.
23. Advanced: `DRIVER1.md`, `SOUNDS.md`, `PEDESTRIAN-AUTHORING.md`,
    `POLY_AND_TRANSPARENCY.md`, `SPOOFED_CITIES.md`, ped `README.md`.

**UTILITIES**

24. `check-deps` — "Check Python Dependencies", job,
    `JERICHO/MODS/bake/tools/require_deps.py --check`.
25. `selftest` — "Run BAKE Self-Tests", job. This one runs three commands
    in sequence (`exportd2.py --selftest`, `pages1.py --selftest`,
    `cosmetics1.py --selftest`). Model it with `argv` returning a list of
    command lists; `runner.py` runs them one after another in the same
    LogWindow and stops at the first failure.
26. `open-bank-folder` — "Open Current Bank Folder", kind `open`, icon
    `folder`, needs `bank`.
27. Advanced: `open-out` "Open tools/car/out", `open-config`
    "Open JERICHO/CONFIG", `pytest-car` "Run Car Test Suite" (job,
    `python -m pytest JERICHO/MODS/bake/tools/car -q`).

**LINKS** (kind `url`, icon `web`)

28. `link-github` — "JERICHO on GitHub", `https://github.com/Njurse/JERICHO`
    (the repo's `origin`).

---

## 5. Running things: `runner.py`

One function per kind. All use `sys.executable` for Python scripts and the repo
root as `cwd` (the tools and `BAKE_D1_CARS.bat` assume they run from there).

```python
import os, subprocess, sys, threading, queue, webbrowser

NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
NO_WINDOW   = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def build_cmd(ctx, action, values):
    """Return a list of argv lists (usually one). Pure: no I/O, unit-tested."""

def start_job(cmds, cwd, out_q):
    """Run each argv in turn on a worker thread. Put ("line", text),
    ("exit", code) and finally ("done", ok) on out_q. Never touch Tk here."""
    def work():
        for argv in cmds:
            p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace",
                                 bufsize=1, creationflags=NO_WINDOW,
                                 env={**os.environ, "PYTHONUNBUFFERED": "1"})
            out_q.put(("cmd", subprocess.list2cmdline(argv)))
            for line in p.stdout:
                out_q.put(("line", line.rstrip("\n")))
            code = p.wait()
            out_q.put(("exit", code))
            if code != 0:
                out_q.put(("done", False)); return
        out_q.put(("done", True))
    t = threading.Thread(target=work, daemon=True); t.start(); return t

def start_gui(argv, cwd):
    # detached; its own window, no console flash
    return subprocess.Popen(argv, cwd=cwd, creationflags=NO_WINDOW)

def start_console(argv, cwd):
    # .bat files: ["cmd", "/c", path, *args]; interactive python: [python, script]
    return subprocess.Popen(argv, cwd=cwd, creationflags=NEW_CONSOLE)

def open_target(path_or_url, kind):
    if kind == "url": webbrowser.open(path_or_url)
    else: os.startfile(path_or_url)   # Windows; xdg-open on Linux
```

Rules:

* **Never block the Tk main loop.** Jobs run on a thread; the LogWindow polls
  `out_q` with `after(50, ...)`, the pattern `jericho_setup/gui.py` uses
  (`self.after(80, self._poll)`).
* `.bat` files always go through `start_console`: `BAKE_D1_CARS.bat` ends in
  `pause` and the bank wizards use `choice`/`set /p`, which need a real
  console. Do not pipe them.
* Log the exact command line first (`subprocess.list2cmdline`), like the
  setup GUI does, so a user can paste it into a terminal.
* Only one job at a time. While a job runs, job rows show as disabled; gui,
  console, url and open rows stay usable.
* Linux/macOS: `BAKE_D1_CARS.sh` exists beside the `.bat`. Pick the `.sh`
  when `os.name != "nt"`, run it with `["bash", path]` in a job instead of a
  console, and replace `os.startfile` with `xdg-open`/`open`. The per-bank
  `*.bat` scripts have no `.sh` twins; disable those rows off Windows and say
  so in the tooltip.

### Errors

The BAKE tools fail with `SystemExit("message")`, which prints the message on
stderr and exits 1. Because stderr is merged into the log, the **last
non-empty line** of the log is the reason. On a failed job:

1. Keep the LogWindow open, colour the final status line `ERR`.
2. Show `messagebox.showerror(action.label, last_line)`.
3. Append the full log to `JERICHO/MODS/bake/tools/sdk/logs/<action-id>.log`
   (create the folder; it must be gitignored).

Before running, check `needs`: no bank selected, no Driver 2 levels folder, or
no Driver 1 levels folder each produce a clear message naming the folder that
is missing (reuse the wording style of `BAKE_D1_CARS.bat`'s `STEP / CAUSE /
TODO` messages), and the command is not started.

`FileNotFoundError` from `Popen` (Python missing, bat moved) and any exception
in the click handler are caught and shown the same way. The window must never
close on an error.

---

## 6. Dropdowns and settings

* **Source city**: values are `CHICAGO`, `HAVANA`, `VEGAS`, `RIO` (the
  `--city` choices `make_new_bank.py` accepts). It is the default for the
  `new-bank` and `export-city` forms.
* **Current bank**: every folder with a `bank.json` under the roots in §2,
  displayed as `NAME (parent)` where `parent` is the owning mod folder or
  `basebank`/`exportd2`, sorted by name. Add a last entry `Browse…` that asks
  for a folder and accepts it only if it contains `bank.json`. Changing the
  bank re-evaluates which rows are enabled.
* Discovery lives in `paths.find_banks(repo) -> list[tuple[str, str]]`
  (label, abs folder). Use `glob` on the explicit roots; do not walk the whole
  repo (it holds game data and build trees).
* `settings.py` saves `{"city": ..., "bank": ..., "extra_banks": [...],
  "show_advanced": false, "docs_url": "", "d2_levels": "", "d1_levels": ""}`
  to `JERICHO/CONFIG/bake_sdk.json` on every change. Read failures fall back
  to defaults silently (same as `_pref` in `jericho_setup/gui.py`). Empty
  `d2_levels`/`d1_levels` mean "auto-detect" with the order in §2.

---

## 7. Implementation tasks

Each task ends with checks. Run them before starting the next task.

### Task 1 — Scaffold and paths

Create the folder layout in §3 with empty modules. Implement `paths.py`:

* `repo_root(start=__file__)`: walk up until
  `JERICHO/MODS/bake/tools/car/bake.py` exists; raise a clear error if not.
* `d2_levels(repo, override="")`, `d1_levels(repo, override="")`: return the
  first existing folder from the override, then the candidates in §2, or
  `None`. For D2, require `HAVANA.LEV` inside (the same check
  `BAKE_D1_CARS.bat` makes).
* `find_banks(repo)`.

Checks:
* `python -c "from sdk import paths; r=paths.repo_root(); print(r)"` run from
  `tools/sdk` prints the repo root.
* `find_banks` returns at least the four mod banks listed in §2 and
  `T/out/basebank/EXAMPLE`.

### Task 2 — Registry and actions

Write `registry.py` and every action in §4 in `actions.py`. Implement
`validate()`.

Checks (in `test_sdk.py`, run with `python -m pytest tools/sdk -q` from
`JERICHO/MODS/bake`, or plain `python test_sdk.py`):
* `validate(REGISTRY, repo)` returns `[]`.
* Action ids are unique; every section in `REGISTRY` is in `SECTIONS`.
* `build_cmd` for `new-bank` with `name="test"`, `city="HAVANA"`, `model=2`,
  `slot=1`, no `out` returns
  `[[python, <abs T>/make_new_bank.py, "--name", "test", "--city", "HAVANA",
  "--model", "2", "--slot", "1", "--game-data", <d2>]]`.
* `build_cmd` for `export-city` with `ALL` contains the levels folder and
  `--all`.
* `build_cmd` for `selftest` returns three commands.

### Task 3 — Theme, icons and the static window

Write `theme.py`, `make_icons.py` (run it once; commit the PNGs),
`widgets.py` (`SectionHeader`, `LinkRow`, `Tooltip`) and `app.py` building
sections and rows from `REGISTRY` with click handlers that only print the
action id.

`LinkRow` essentials:

```python
class LinkRow(tk.Label):
    def __init__(self, master, text, image, command, tooltip=""):
        super().__init__(master, text="  " + text, image=image, compound="left",
                         anchor="w", bg=BG, fg=ROW_FG, font=ROW_FONT,
                         padx=18, pady=1, cursor="hand2")
        self._command, self._enabled = command, True
        self.bind("<Enter>", lambda e: self._enabled and self.config(bg=CARD, fg=TX))
        self.bind("<Leave>", lambda e: self.config(bg=BG, fg=ROW_FG if self._enabled else DIS))
        self.bind("<Button-1>", lambda e: self._enabled and self._command())
    def set_enabled(self, on, why=""):
        self._enabled = on
        self.config(fg=ROW_FG if on else DIS, cursor="hand2" if on else "arrow")
```

Rows also take keyboard focus (`takefocus=1`, `<Return>` runs, focus draws a
1 px `AC` highlight) so the window is usable without a mouse.

Checks:
* The window opens at 320 px wide, cannot be resized, and every row in §4
  that is not advanced appears under the right header.
* Hovering a row changes its background; leaving restores it.
* Right-click → "Show advanced tools" adds the advanced rows and the window
  grows to fit; toggling back shrinks it.
* Screenshot it beside the reference image and compare spacing: headers
  ~18 px tall, rows ~20 px tall, 8 px between sections.

### Task 4 — Runner and LogWindow

Implement `runner.py` (§5) and `logwin.py`: a `Toplevel` with a dark `Text`
(`HDR` background, `Consolas` 9, read-only), a status line, and "Copy log" /
"Close" buttons. Wire `kind="job"` actions to it.

Checks:
* "Check Python Dependencies" streams `require_deps.py --check` output live
  and ends with a green status.
* Temporarily point an action at a script that does
  `raise SystemExit("boom")`: the log ends in red, an error dialog says
  `boom`, the main window stays open. Remove the test action.
* While a job runs, the main window still moves, hovers and opens docs.

### Task 5 — Other kinds

Wire `gui`, `console`, `url`, `open`.

Checks:
* "Car Portrait Maker" opens its window and the SDK stays responsive.
* "Bank Wizard (console)" with no bank selected opens `make_wizard.bat` in a
  new console.
* "Car Bank Format" opens `bank-schema.md` in the default app.
* "JERICHO on GitHub" opens the browser.

### Task 6 — Forms

Write `forms.py`: a modal `FormDialog(parent, title, fields, initial)` that
lays out one row per `Field` (ttk Entry, Spinbox for `int`, Combobox for
`choice`, Entry + "…" button using `filedialog` for `file`/`dir`), validates
required fields and ints, and returns a dict or `None` on Cancel. Validate
`new-bank`'s name in the dialog with the same rule `make_new_bank.py`'s
`_sanitize_name` uses (letters, digits, underscore; it upper-cases).

Checks:
* "Create a New Car Bank…" with name `SDKTEST`, CHICAGO, model 1, slot 1
  creates `T/out/basebank/SDKTEST/bank.json` and `wizard.bat`, then the
  Current bank dropdown shows and selects `SDKTEST (basebank)`. Delete the
  folder afterwards.
* Name `bad name!` is refused in the dialog, before any process starts.
* "Export a City's Cars…" for HAVANA into a temp folder writes
  `<tmp>/HAVANA/bank/bank.json`.

### Task 7 — Dropdowns, enabling rules and settings

Wire the two comboboxes, `Browse…`, `settings.py`, and the enable/disable
rules (`needs`, one job at a time, Windows-only rows).

Checks:
* Restarting the SDK restores the last city, bank and advanced toggle.
* With no bank selected, bank rows are grey and their tooltip says
  "Pick a bank in Current bank first".
* Renaming `DRIVER2/LEVELS` away (or pointing `d2_levels` at an empty folder)
  disables "Create a New Car Bank…" with a tooltip naming the folder it
  looked in.

### Task 8 — Tests

Finish `test_sdk.py` so it runs headless (no `tkinter` import at module
level): registry validation, every `build_cmd`, `find_banks` against a temp
tree with two fake `bank.json` files, and settings round-trip with a corrupt
JSON file.

Check: `python -m pytest JERICHO/MODS/bake/tools/sdk -q` passes on a machine
with no display.

### Task 9 — Launcher and docs

* `BAKE_SDK.bat` at the repo root: `cd /d "%~dp0"`, find `python` or
  `py -3` exactly like `SETUP_JERICHO.bat`, then
  `start "" pythonw JERICHO\MODS\bake\tools\sdk\bake_sdk.py` (fall back to
  `python` if `pythonw` is missing) so no console stays open.
* `JERICHO/MODS/bake/tools/sdk/README.md`: what it is, how to run it, and
  "How to add a tool" (one `Action` in `actions.py`, run `test_sdk.py`).
* Add one line to `JERICHO/MODS/bake/tools/README.md`'s suite table:
  `| sdk | sdk/ | the BAKE SDK launcher window |`.
* Add `tools/sdk/logs/` to the bake module's `.gitignore`.

Check: double-clicking `BAKE_SDK.bat` opens the window with no console left
behind.

---

## 8. Constraints

* Python 3 standard library + tkinter only at runtime. Pillow is allowed only
  in `make_icons.py`. Do not add customtkinter.
* Do not edit any existing BAKE tool to make the SDK work. If a tool's CLI is
  awkward (see TODO-2), wrap it in `build_cmd`, and note it in TODO.
* Do not write into `bank.json`; it is input-only (see `T/README.md`).
* Keep each module under ~300 lines; `app.py` is the only one allowed to
  approach that.

---

## 9. TODO and known gaps

* **TODO-1 Docs site URL.** The docs site (`JERICHOBAKE-docs`, Astro
  Starlight) derives its URL from `GITHUB_REPOSITORY` at build time, so there
  is no fixed URL to hard-code. The `docs-site` row reads `docs_url` from
  settings and is disabled until it is set. Fill it in once the site is
  deployed.
* **TODO-2 `register_city.py` has no argparse.** It reads
  `NAME LEV EXEDIR` from `sys.argv` by hand. A "Register Current Bank" row is
  left out of v1 because the SDK has no reliable way to know the game exe
  folder; `rebake.bat` already registers the bank as part of baking. Add the
  row once an `exedir` setting exists (`Ctx.exedir`).
* **TODO-3 Game exe folder.** No tool exposes "where is the built game". The
  per-bank scripts get it baked in by `make_write_scripts.py` (`@EXEDIR@`).
  Add an `exedir` setting with a Browse button if more rows need it.
* **TODO-4 No "list banks" tool.** Bank discovery is the SDK's own glob in
  `paths.find_banks`. If a bank index appears (a generalised
  bank index), read that instead.
* **TODO-5 `.sh` twins.** Only `BAKE_D1_CARS` has a `.sh`. Bank `rebake`,
  `playtest`, `preview` and `wizard` scripts are Windows-only.
* **TODO-6 Pedestrian import/new character.** `jmpped.py import` and
  `add-character` need several paths; v1 leaves them in the console wizard.
  Add forms for them later using `FormDialog`.
* **TODO-7 Optional extras.** `preview_car.py` and `driveby.py` need
  `pygame-ce` / `PyOpenGL` / `numpy`. Before starting them, the SDK can run
  `require_deps.py --check` and show its output if the import would fail.
