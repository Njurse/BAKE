"""The data model for launcher entries. No tkinter - headless-testable."""

import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence


# Row groups, in the order they appear in the window.
SECTIONS = (
    "CAR BANKS", "DRIVER 1", "APPLICATIONS", "PEDESTRIANS",
    "DOCUMENTATION", "UTILITIES", "LINKS",
)

# How runner.py starts an action.
KINDS = ("job", "gui", "console", "url", "open")

# Named entry styles. widgets.EntryStyle implements them; the names live here
# so registry validation does not have to import tkinter.
STYLES = ("default", "primary", "quiet")

# Conditions an action can require before its row is enabled.
NEEDS = ("bank", "d2_levels", "d1_levels", "docs_url")


@dataclass(frozen=True)
class Field:
    """One input in the generic form opened by a "..." row."""

    key: str
    label: str
    kind: str = "text"            # text | int | choice | file | dir
    default: Any = ""
    choices: Sequence[str] = ()
    required: bool = True
    help: str = ""                # shown as a hint under the input
    placeholder: str = ""


@dataclass(frozen=True)
class Action:
    """One clickable row. Adding a tool means adding one of these - no widget
    code changes. `icon` is optional: leave it "" for a text-only row."""

    id: str                        # unique, kebab-case
    section: str                   # one of SECTIONS
    label: str                     # row text; ends with "..." when it opens a form
    icon: str = ""                 # icon file stem, e.g. "bank"; "" = no icon
    kind: str = "job"              # one of KINDS
    script: Optional[str] = None   # repo-relative path (forward slashes)
    argv: Optional[Callable] = None    # (ctx, values) -> list[str] | list[list[str]]
    target: Optional[Callable] = None  # (ctx) -> str, for url / open kinds
    fields: Sequence[Field] = ()   # non-empty -> FormDialog before running
    needs: Sequence[str] = ()      # subset of NEEDS
    advanced: bool = False
    confirm: str = ""              # non-empty -> askokcancel before running
    tooltip: str = ""
    style: str = "default"         # one of STYLES
    summary: str = ""              # one-line description used by skeleton rows


@dataclass(frozen=True)
class Ctx:
    """Read-only snapshot of launcher state, built by app.py at click time."""

    repo: str
    python: str
    tools_car: str
    d2_levels: Optional[str] = None
    d1_levels: Optional[str] = None
    city: str = "CHICAGO"
    bank: Optional[str] = None
    exedir: Optional[str] = None   # TODO-3: no tool exposes this yet
    docs_url: str = ""


def validate(actions, repo_root, icon_names=()):
    """Return a list of problems. Empty list means the registry is sound.

    `icon_names` is optional so headless tests can validate without generating
    the PNG assets; pass the stems from make_icons.py to also check icons.
    """
    problems = []
    seen = set()
    icons = set(icon_names)
    for a in actions:
        where = a.id or "<unnamed>"

        if not a.id or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", a.id):
            problems.append(f"{where}: id must be non-empty kebab-case")
        if a.id in seen:
            problems.append(f"duplicate action id: {a.id}")
        seen.add(a.id)

        if a.section not in SECTIONS:
            problems.append(f"{where}: unknown section {a.section!r}")
        if a.kind not in KINDS:
            problems.append(f"{where}: unknown kind {a.kind!r}")
        if a.style not in STYLES:
            problems.append(f"{where}: unknown style {a.style!r}")
        if a.icon and icons and a.icon not in icons:
            problems.append(f"{where}: unknown icon {a.icon!r}")
        if a.fields and not a.label.rstrip().endswith("\u2026"):
            problems.append(f"{where}: form rows must end their label with '...'")
        for need in a.needs:
            if need not in NEEDS:
                problems.append(f"{where}: unknown need {need!r}")

        if a.script:
            if os.path.isabs(a.script):
                exists = os.path.isfile(a.script)
            else:
                exists = os.path.isfile(os.path.join(repo_root, *a.script.split("/")))
            if not exists and not a.script.startswith("<"):
                problems.append(f"{where}: missing script {a.script!r}")

        if a.kind in ("url", "open") and not (a.target or a.script):
            problems.append(f"{where}: {a.kind} rows need a target")

    return problems
