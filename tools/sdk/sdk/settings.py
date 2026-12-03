"""Load/save JERICHO/CONFIG/bake_sdk.json. Corrupt files fall back silently."""

import json
import os

DEFAULTS = {
    "city": "CHICAGO",
    "bank": "",
    "extra_banks": [],
    "show_advanced": False,
    "docs_url": "",
    "d2_levels": "",
    "d1_levels": "",
}


def path(repo):
    return os.path.join(repo, "JERICHO", "CONFIG", "bake_sdk.json")


def load(repo):
    try:
        with open(path(repo), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return dict(DEFAULTS)
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)
    result = dict(DEFAULTS)
    result.update({k: v for k, v in data.items() if k in DEFAULTS})
    return result


def save(repo, data):
    try:
        target = path(repo)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        merged = dict(DEFAULTS)
        merged.update(data or {})
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(merged, handle, indent=2, sort_keys=True)
        return True
    except OSError:
        return False
