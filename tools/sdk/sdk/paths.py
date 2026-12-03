"""Repo root, game-data and bank discovery. No tkinter, no side effects."""

import glob
import os

CAR_REL = "JERICHO/MODS/bake/tools/car"
MARKER = CAR_REL + "/bake.py"


def repo_root(start=__file__):
    """Walk up from `start` until the JERICHO marker is found."""
    here = os.path.abspath(start)
    if os.path.isfile(here):
        here = os.path.dirname(here)
    while True:
        if os.path.isfile(os.path.join(here, *MARKER.split("/"))):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            raise RuntimeError(
                "BAKE SDK: could not find the JERICHO repo root "
                f"(looked for {MARKER} above {os.path.abspath(start)})."
            )
        here = parent


def _first_dir(candidates):
    return next((p for p in candidates if p and os.path.isdir(p)), None)


def d2_levels(repo, override=""):
    """Driver 2 LEVELS folder: override first, then the two known locations.

    Requires HAVANA.LEV inside, the same check BAKE_D1_CARS.bat makes.
    """
    candidates = ([override] if override else []) + [
        os.path.join(repo, "DRIVER2", "LEVELS"),
        os.path.join(repo, "src_rebuild", "bin", "Release_dev", "DRIVER2", "LEVELS"),
    ]
    for candidate in candidates:
        if (candidate and os.path.isdir(candidate)
                and os.path.isfile(os.path.join(candidate, "HAVANA.LEV"))):
            return candidate
    return None


def d1_levels(repo, override=""):
    """Driver 1 LEVELS folder. Euro Demo 43 is the second choice."""
    candidates = ([override] if override else []) + [
        os.path.join(repo, "DRIVER", "LEVELS"),
        os.path.join(repo, "EURO43", "LEVELS"),
    ]
    return _first_dir(candidates)


def find_banks(repo):
    """Return sorted (label, abs folder) pairs for every folder with bank.json.

    Only the documented roots are globbed - the repo also holds game data and
    build trees, so walking all of it would be slow and noisy.
    """
    car = os.path.join(repo, *CAR_REL.split("/"))
    patterns = (
        (os.path.join(car, "out", "basebank", "*"), "basebank"),
        (os.path.join(car, "out", "exportd2", "*", "bank"), "exportd2"),
        (os.path.join(repo, "JERICHO", "MODS", "*", "banks", "*"), None),
    )
    found = {}
    for pattern, fixed_parent in patterns:
        for folder in glob.glob(pattern):
            if not os.path.isfile(os.path.join(folder, "bank.json")):
                continue
            folder = os.path.abspath(folder)
            key = os.path.normcase(folder)
            if key in found:
                continue
            if fixed_parent == "exportd2":
                # <CITY>/bank/bank.json - the city is the interesting name
                name, parent = os.path.basename(os.path.dirname(folder)), "exportd2"
            elif fixed_parent:
                name, parent = os.path.basename(folder), fixed_parent
            else:
                # <MOD>/banks/<BANK>/bank.json - the mod owns the bank
                name = os.path.basename(folder)
                parent = os.path.basename(os.path.dirname(os.path.dirname(folder)))
            label = f"{name} ({parent})"
            found[key] = (label, folder)
    return sorted(found.values(), key=lambda item: (item[0].lower(), item[0]))
