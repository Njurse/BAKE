"""displaynames.py - the checked-in menu-label list the importers apply.

tools/car/display_names.json maps, per import source, a bank's name to its menu
label and each source car (by the key that importer already uses) to a label.
The importers call apply() while they write bank.json, so a player who rebakes
gets the labels. Empty / unset / equal-to-the-name = no label, the game's
fallback. Sections: driver2, driver1, driver1_beta (BETAMIAMI), driver1_pc.
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(HERE, "display_names.json")


def load(path=None):
    path = path or DEFAULT_PATH
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def section_for(kind, bank_name):
    """The section an exportd2 bank belongs to: kind is exportd2's kind_name
    ('driver1', 'driver2', 'driver2-demo'); the Driver 1 beta is the BETAMIAMI bank."""
    if str(bank_name).upper() == "BETAMIAMI":
        return "driver1_beta"
    return "driver1" if kind == "driver1" else "driver2"


def lookup(section, bank_name, path=None):
    """(pack label or "", {car key: label}) for a bank; both empty when unlisted."""
    entries = (load(path).get(section) or {})
    want = str(bank_name).upper()
    for name, entry in entries.items():
        if name.upper() == want and isinstance(entry, dict):
            pack = (entry.get("pack") or "").strip()
            cars = {str(k): v.strip() for k, v in (entry.get("cars") or {}).items()
                    if isinstance(v, str) and v.strip()}
            return ("" if pack.upper() == want else pack), cars
    return "", {}
