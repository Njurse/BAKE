# BAKE SDK launcher

One small, fixed-size window that reaches every BAKE tool: grouped rows under
uppercase headers, optional icons, a bank selector and a Close button. It is
modelled on Valve's Source SDK launcher.

## Run it

* Double-click `BAKE_SDK.bat` at the repo root (uses `pythonw`, no console
  stays open), **or**
* `python JERICHO/MODS/bake/tools/sdk/bake_sdk.py`

The window is non-resizable (~347x567). The link list scrolls when advanced
rows are enabled, so the window never grows tall. Right-click anywhere for:

* **Show advanced tools** - adds the hidden rows and grows the window.
* **Run tools for real** - switches from skeleton panels to real execution.
* **Reload banks** - re-scan the bank roots after adding a bank on disk.

## Theme and entry styles

`sdk/theme.py` owns the dark, moody JERICHO palette: deep teal-black surfaces
(`#101a19` window, `#0c1413` recessed list, `#182725` header/footer bands),
pale teal text (`#e6f5f1`) and a bright teal accent (`#00b3a4`) used for ticks,
buttons, progress, focus rings and icons. Every colour - including ttk entries,
spinboxes, comboboxes, menus, scrollbars and the generated icons - comes from
that one module. `sdk/widgets.py` defines a tiny style system:

* `EntryStyle` is a frozen bundle of colours and padding.
* `STYLES` is the named catalogue: `default`, `primary`, `quiet`.
* A row takes `style=<name>` or `style=EntryStyle(...)`. Add a style to
  `STYLES` and it is available to every row - no widget code changes.

Icons are **per-row and optional**: set `icon="bank"` on an `Action` to show
`icons/bank.png`; leave `icon=""` for a text-only row (a 16px spacer keeps the
text aligned). Add new glyphs to `make_icons.py`, run it, and commit the PNGs.
Pillow is needed only for that generation step, never at runtime.

## Running rows

Rows are wired to the real tools. `sdk/runner.py` builds the command line and
launches it. Jobs stream into a themed **LogWindow**: teal RUNNING chip and
indeterminate progress bar, a read-only command preview, colour-coded output
(commands teal, errors red, success green), and Copy log / Open log folder /
Close buttons. On failure an inline red banner shows the reason and the full
log is saved to `tools/sdk/logs/`. Console/GUI/URL/file rows get a small
self-dismissing launch toast instead. Confirmations and errors use themed
dialogs (`sdk/dialogs.py`) rather than the native Tk message box.
GUIs open detached, `.bat` tools open in their own console, docs open in the
default app and URLs in the browser. Jobs run one at a time - job rows are
disabled while one is running, but the rest of the window stays usable.

Creating or exporting a bank re-scans the bank roots and selects what was
created automatically. No BAKE tool was changed to make this work - awkward
CLIs are wrapped in `build_cmd`.

Untick **Run tools for real** in the right-click menu (or set
`app.REAL_RUN = False`) for a skeleton preview: the row shows its summary,
form values and the exact command it would launch instead of running it.

## How to add a tool

1. Add one `Action` to `REGISTRY` in `sdk/actions.py`. Pick a `kind`
   (`job`, `gui`, `console`, `url`, `open`), an optional `icon`, an optional
   `style`, and either `script` + `argv(ctx, values)` or a `target(ctx)`.
   Rows that need a form declare `fields`; rows that need state declare
   `needs`; set `advanced=True` to hide a row behind the right-click toggle.
2. Run `python test_sdk.py` (or `python -m pytest tools/sdk -q` from
   `JERICHO/MODS/bake`). `validate()` checks ids, sections, styles, icons,
   scripts and form labels before the window ever opens.
3. If a tool needs a new flag, wrap it in `build_cmd` rather than editing the
   tool, and note the gap in `docs/BAKE_SDK_GUIDE.md`.

## Layout

| file | job |
| --- | --- |
| `bake_sdk.py` | entry point |
| `sdk/actions.py` | every row, declared as data |
| `sdk/registry.py` | `Action`, `Field`, `Ctx`, `validate()` |
| `sdk/paths.py` | repo root, game data and bank discovery |
| `sdk/settings.py` | `JERICHO/CONFIG/bake_sdk.json` round-trip |
| `sdk/runner.py` | pure `build_cmd()` + subprocess launchers |
| `sdk/theme.py` | colours, fonts, ttk styles |
| `sdk/widgets.py` | entry styles, `LinkRow`, `SectionHeader`, `Tooltip` |
| `sdk/forms.py` | generic `FormDialog` and skeleton panel |
| `sdk/logwin.py` | live log window for jobs |
| `sdk/app.py` | assembles the window from the registry |
| `make_icons.py` | regenerates the 16x16 PNGs |
| `test_sdk.py` | headless tests (no display needed) |

`paths`, `registry`, `actions`, `runner` and `settings` never import tkinter,
so they are testable without a display. Failed job output is appended to
`tools/sdk/logs/<action-id>.log` (gitignored).
