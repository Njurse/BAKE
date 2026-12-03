"""Every launcher row, declared as data.

Adding a tool = adding one Action here. The UI, forms, runner and skeletons are
all driven by these definitions. Icons are optional: omit `icon` for a
text-only row. `style` picks one of the named styles in widgets.EntryStyle.
"""

import os

from .registry import Action, Field
from .runner import lev_path

T = "JERICHO/MODS/bake/tools/car"
PED = "JERICHO/MODS/bake/tools/ped"
DOCS = "JERICHO/MODS/bake/docs"

D2_CITIES = ("CHICAGO", "HAVANA", "VEGAS", "RIO")
EXPORT_CITIES = D2_CITIES + ("ALL",)


def _t(ctx, *parts):
    return os.path.join(ctx.tools_car, *parts)


# --- argv builders -----------------------------------------------------------
def _new_bank(ctx, v):
    """Return just the arguments; runner.build_cmd prepends python + script."""
    args = ["--name", v.name, "--city", v.city or ctx.city,
            "--model", str(v.model), "--slot", str(v.slot),
            "--game-data", ctx.d2_levels or ""]
    if v.out:
        args += ["--out", v.out]
    return args


def _export_city(ctx, v):
    city = v.city or ctx.city
    out = v.out or _t(ctx, "out", "exportd2")
    args = []
    if city == "ALL":
        args += [ctx.d2_levels or "", "--all"]
    else:
        args += [lev_path(ctx, city)]
    args += ["-o", out]
    if str(v.bank).lower() in ("no", "false", "0"):
        args.append("--no-bank")
    return args


def _bank_json(ctx):
    return os.path.join(ctx.bank or "", "bank.json")


def _bank_lev(ctx):
    if not ctx.bank:
        return ""
    for name in sorted(os.listdir(ctx.bank)):
        if name.lower().endswith(".lev"):
            return os.path.join(ctx.bank, name)
    return _bank_json(ctx)


def _export_editable(ctx, v):
    return [_bank_lev(ctx), "-o", os.path.join(ctx.bank or "", "work")]


# --- field sets --------------------------------------------------------------
NEW_BANK_FIELDS = (
    Field("name", "Bank name", help="letters, digits, underscore"),
    Field("city", "City", "choice", choices=D2_CITIES),
    Field("model", "Model", "int", default=1),
    Field("slot", "Slot", "int", default=1, help="0 means no car"),
    Field("out", "Output folder", "dir", default="", required=False,
          help="blank = tools/car/out/basebank/NAME", placeholder="(default)"),
)
EXPORT_FIELDS = (
    Field("city", "City", "choice", choices=EXPORT_CITIES),
    Field("out", "Output folder", "dir", default="", required=False,
          placeholder="(default: tools/car/out/exportd2)"),
    Field("bank", "Write loadable bank?", "choice", default="yes",
          choices=("yes", "no")),
)
D1PC_FIELDS = (
    Field("level", "Source LEVEL", "file", help="Driver 1 PC .LEVEL file"),
    Field("out", "Output folder", "dir", default="", required=False,
          placeholder="(default: tools/car/out/pc_export)"),
)


# --- registry ----------------------------------------------------------------
REGISTRY = (
    # CAR BANKS ---------------------------------------------------------------
    Action("new-bank", "CAR BANKS", "Create a New Car Bank\u2026", "bank",
           "job", T + "/make_new_bank.py", _new_bank, fields=NEW_BANK_FIELDS,
           needs=("d2_levels",),
           tooltip="Scaffolds a one-car Driver 2 bank. Needs a Driver 2 LEVELS folder.",
           summary="Scaffold bank.json, the LEV/LCF pair, cars/, build/ and helper .bat files."),
    Action("export-city", "CAR BANKS", "Export a City's Cars\u2026", "export",
           "job", T + "/exportd2.py", _export_city, fields=EXPORT_FIELDS,
           needs=("d2_levels",),
           tooltip="Exports a city's cars to an editable package and a carhacks bank.",
           summary="Export one (or every) D2 city's cars to an editable package + bank."),
    Action("bake-bank", "CAR BANKS", "Bake Current Bank", "bake",
           "console", needs=("bank",), style="primary",
           tooltip="Pick a bank in Current bank first.",
           summary="Rebuild the selected bank into its .LEV via the bank's rebake.bat."),
    Action("preview-bank", "CAR BANKS", "Preview Current Bank", "preview",
           "gui", T + "/preview_car.py",
           lambda ctx, v: [ctx.bank], needs=("bank",),
           tooltip="Pick a bank in Current bank first.",
           summary="Open the rotating in-window preview of the bank's authoring art."),
    Action("playtest-bank", "CAR BANKS", "Playtest Current Bank", "preview",
           "console", needs=("bank",),
           tooltip="Pick a bank in Current bank first.",
           summary="Launch the game with the selected bank via the bank's playtest.bat."),
    Action("bank-wizard", "CAR BANKS", "Open Bank Wizard (console)", "console",
           "console", tooltip="Uses the selected bank's wizard.bat, or the global one.",
           summary="Open the interactive new-bank / manage-bank / export-city menu."),

    # advanced CAR BANKS ------------------------------------------------------
    Action("check-bank", "CAR BANKS", "Check Current Bank", "tool",
           "job", T + "/carbank_bake.py",
           lambda ctx, v: [_bank_json(ctx), "--check"], needs=("bank",), advanced=True,
           tooltip="Pick a bank in Current bank first.", summary="Validate the selected bank's bank.json."),
    Action("export-editable", "CAR BANKS", "Export Bank to Editable Files", "export",
           "job", T + "/carbank_export.py", _export_editable, needs=("bank",), advanced=True,
           tooltip="Pick a bank in Current bank first.", summary="Write the baked bank back to the editable OBJ/JSON layout."),
    Action("refresh-scripts", "CAR BANKS", "Refresh Bank Scripts", "tool",
           "job", T + "/make_write_scripts.py",
           lambda ctx, v: [_bank_json(ctx), "--force"], needs=("bank",), advanced=True,
           tooltip="Pick a bank in Current bank first.", summary="Regenerate the bank's rebake/playtest/preview/wizard .bat files."),
    Action("check-damaged", "CAR BANKS", "Check Damaged Models", "tool",
           "job", T + "/rebuild_damaged.py",
           lambda ctx, v: [ctx.bank, "--check"], needs=("bank",), advanced=True,
           tooltip="Pick a bank in Current bank first.", summary="Check damaged OBJs against their edited clean OBJs."),
    Action("check-palette", "CAR BANKS", "Check Bank Palette", "tool",
           "job", T + "/carbank_palette.py",
           lambda ctx, v: [_bank_json(ctx), "--check"], needs=("bank",), advanced=True,
           tooltip="Pick a bank in Current bank first.", summary="Validate palette.json against the bank's palette source."),

    # DRIVER 1 ---------------------------------------------------------------
    Action("bake-d1", "DRIVER 1", "Bake All Driver 1 Cars", "bake",
           "console", "BAKE_D1_CARS.bat", style="primary",
           confirm="This rebuilds JERICHO\\MODS\\carhacks\\D1CARS from your Driver 1 data. Continue?",
           summary="Full Player bake: peds, maps, seven cities, cosmetics, sounds and portraits."),
    Action("bake-d1-portraits", "DRIVER 1", "Rebuild Driver 1 Portraits Only", "app",
           "console", "BAKE_D1_CARS.bat",
           summary="Repack the D1 car-select portraits without re-baking the cars."),
    Action("export-d1pc", "DRIVER 1", "Export Driver 1 PC Cars\u2026", "export",
           "job", T + "/pc_export_all.py",
           lambda ctx, v: [v.level, "-o", v.out or _t(ctx, "out", "pc_export")],
           fields=D1PC_FIELDS, advanced=True,
           summary="Export every Driver 1 PC car from a level."),

    # APPLICATIONS -----------------------------------------------------------
    Action("portrait-maker", "APPLICATIONS", "Car Portrait Maker", "app",
           "gui", T + "/applications/bake_portrait_helper.py",
           summary="Tk app that renders car-select portraits from bank art."),
    Action("handling-d1", "APPLICATIONS", "Handling Inspector (Driver 1 PS1)", "app",
           "gui", T + "/applications/d1_handling_extractor.py",
           summary="Inspect Driver 1 PS1 handling data in a Tk window."),
    Action("handling-dpc", "APPLICATIONS", "Handling Inspector (Driver 1 PC)", "app",
           "gui", T + "/applications/dpc_handling_extractor.py", advanced=True,
           summary="Inspect Driver 1 PC handling data in a Tk window."),
    Action("handling-export", "APPLICATIONS", "Export Handling Tables", "app",
           "gui", T + "/applications/handling_data.py", advanced=True,
           summary="Ask for files and export both games' handling tables."),
    Action("driveby", "APPLICATIONS", "Drive-by Preview", "preview",
           "gui", T + "/driveby.py", advanced=True,
           summary="Live window with one pool car and engine sound."),
    Action("jericho-setup", "APPLICATIONS", "JERICHO Game Setup", "app",
           "console", "jericho_setup.py",
           summary="Guided game-disc setup (falls back to a text prompt without customtkinter)."),

    # PEDESTRIANS ------------------------------------------------------------
    Action("ped-wizard", "PEDESTRIANS", "Pedestrian Wizard (console)", "console",
           "console", PED + "/jmpped_wizard.py",
           summary="Interactive JMPPED wizard: extract, import, bake and migrate."),
    Action("ped-status", "PEDESTRIANS", "Pedestrian Archive Status", "tool",
           "job", PED + "/jmpped.py", lambda ctx, v: ["status"], advanced=True,
           summary="Report the state of the pedestrian archive."),
    Action("ped-bake", "PEDESTRIANS", "Bake Pedestrians", "bake",
           "job", PED + "/jmpped.py", lambda ctx, v: ["bake"], advanced=True,
           summary="Bake the current pedestrian project."),
    Action("ped-preview", "PEDESTRIANS", "Preview Pedestrians", "preview",
           "job", PED + "/jmpped.py", lambda ctx, v: ["preview"], advanced=True,
           summary="Preview the current pedestrian project."),

    # DOCUMENTATION ----------------------------------------------------------
    Action("docs-site", "DOCUMENTATION", "BAKE Documentation Site", "web",
           "url", target=lambda ctx: ctx.docs_url, needs=("docs_url",),
           tooltip="Set docs_url in JERICHO/CONFIG/bake_sdk.json (TODO-1).",
           summary="Open the hosted BAKE docs once docs_url is configured."),
    Action("doc-bank-schema", "DOCUMENTATION", "Car Bank Format", "doc",
           "open", T + "/bank-schema.md", summary="Open bank-schema.md."),
    Action("doc-car-bake", "DOCUMENTATION", "Car Bake Guide", "doc",
           "open", DOCS + "/CAR_BAKE.md", summary="Open the car bake guide."),
    Action("doc-car-tools", "DOCUMENTATION", "Car Tools Reference", "doc",
           "open", T + "/README.md", summary="Open the car tools reference."),
    Action("doc-driver1", "DOCUMENTATION", "Driver 1 Guide", "doc",
           "open", DOCS + "/DRIVER1.md", advanced=True, summary="Open DRIVER1.md."),
    Action("doc-sounds", "DOCUMENTATION", "Sounds Guide", "doc",
           "open", DOCS + "/SOUNDS.md", advanced=True, summary="Open SOUNDS.md."),
    Action("doc-ped", "DOCUMENTATION", "Pedestrian Authoring", "doc",
           "open", DOCS + "/PEDESTRIAN-AUTHORING.md", advanced=True,
           summary="Open the pedestrian authoring guide."),
    Action("doc-poly", "DOCUMENTATION", "Poly & Transparency", "doc",
           "open", DOCS + "/POLY_AND_TRANSPARENCY.md", advanced=True,
           summary="Open the poly and transparency notes."),
    Action("doc-spoofed", "DOCUMENTATION", "Spoofed Cities", "doc",
           "open", DOCS + "/SPOOFED_CITIES.md", advanced=True,
           summary="Open the spoofed cities notes."),
    Action("doc-ped-readme", "DOCUMENTATION", "Pedestrian Tools Reference", "doc",
           "open", PED + "/README.md", advanced=True, summary="Open the ped tools README."),

    # UTILITIES --------------------------------------------------------------
    Action("check-deps", "UTILITIES", "Check Python Dependencies", "tool",
           "job", "JERICHO/MODS/bake/tools/require_deps.py",
           lambda ctx, v: ["--check"],
           summary="Report missing Python packages without installing them."),
    Action("selftest", "UTILITIES", "Run BAKE Self-Tests", "tool",
           "job", T + "/exportd2.py",
           summary="Run the exportd2, pages1 and cosmetics1 self-tests in sequence."),
    Action("open-bank-folder", "UTILITIES", "Open Current Bank Folder", "folder",
           "open", target=lambda ctx: ctx.bank or "", needs=("bank",),
           tooltip="Pick a bank in Current bank first.",
           summary="Open the selected bank's folder in Explorer."),
    Action("open-out", "UTILITIES", "Open tools/car/out", "folder",
           "open", target=lambda ctx: _t(ctx, "out"), advanced=True,
           summary="Open the car tools output folder."),
    Action("open-config", "UTILITIES", "Open JERICHO/CONFIG", "folder",
           "open", target=lambda ctx: os.path.join(ctx.repo, "JERICHO", "CONFIG"),
           advanced=True, summary="Open the game config folder."),
    Action("pytest-car", "UTILITIES", "Run Car Test Suite", "tool",
           "job", advanced=True, summary="Run pytest over the car tools test suite."),

    # LINKS ------------------------------------------------------------------
    Action("link-github", "LINKS", "JERICHO on GitHub", "web",
           "url", target=lambda ctx: "https://github.com/Njurse/JERICHO",
           summary="Open the JERICHO repository in the browser."),
)

# Optional tool folders. The ped tools are left out of the player package, and
# tools/car/applications is not in every checkout. Rows that point into a missing
# folder would only be dead links, so they are built only when the folder exists.
APPS = T + "/applications"


def _present(rel):
    try:
        from .paths import repo_root
        return os.path.isdir(os.path.join(repo_root(), *rel.split("/")))
    except Exception:
        return True


_missing = tuple(rel for rel in (PED, APPS) if not _present(rel))
if _missing:
    REGISTRY = tuple(a for a in REGISTRY
                     if not any((a.script or "").startswith(rel + "/") for rel in _missing)
                     and not (PED in _missing and a.section == "PEDESTRIANS"))

BY_ID = {action.id: action for action in REGISTRY}
