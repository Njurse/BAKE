"""Headless tests: no tkinter import at module level.

Run with `python -m pytest tools/sdk -q` from JERICHO/MODS/bake, or simply
`python test_sdk.py` from this folder.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sdk import paths, settings  # noqa: E402
from sdk.actions import REGISTRY  # noqa: E402
from sdk.registry import SECTIONS, Ctx, validate  # noqa: E402
from sdk.runner import build_cmd  # noqa: E402

REPO = paths.repo_root()
T = "JERICHO/MODS/bake/tools/car"
ICONS = ("bank", "export", "bake", "preview", "app",
         "console", "doc", "web", "tool", "folder")


def make_ctx(d2=r"C:\fake\DRIVER2\LEVELS", d1=None):
    return Ctx(repo=REPO, python=sys.executable,
               tools_car=os.path.join(REPO, *T.split("/")),
               d2_levels=d2, d1_levels=d1, city="CHICAGO")


class RegistryTests(unittest.TestCase):
    def test_validate_is_clean(self):
        self.assertEqual(validate(REGISTRY, REPO, ICONS), [])

    def test_ids_unique_and_sections_known(self):
        ids = [a.id for a in REGISTRY]
        self.assertEqual(len(ids), len(set(ids)))
        for action in REGISTRY:
            self.assertIn(action.section, SECTIONS)

    def test_icons_optional_and_known(self):
        for action in REGISTRY:
            if action.icon:
                self.assertIn(action.icon, ICONS)


class BuildCmdTests(unittest.TestCase):
    def test_new_bank(self):
        ctx = make_ctx()
        action = next(a for a in REGISTRY if a.id == "new-bank")
        got = build_cmd(ctx, action, dict(name="test", city="HAVANA",
                                          model=2, slot=1, out=""))
        want = [[sys.executable, os.path.join(ctx.tools_car, "make_new_bank.py"),
                 "--name", "test", "--city", "HAVANA", "--model", "2",
                 "--slot", "1", "--game-data", ctx.d2_levels]]
        self.assertEqual(got, want)

    def test_new_bank_out(self):
        ctx = make_ctx()
        action = next(a for a in REGISTRY if a.id == "new-bank")
        got = build_cmd(ctx, action, dict(name="sdk", city="RIO", model=1,
                                          slot=0, out=r"C:\tmp\sdk"))
        self.assertIn("--out", got[0])
        self.assertEqual(got[0][-2:], ["--out", r"C:\tmp\sdk"])

    def test_export_city_all(self):
        ctx = make_ctx()
        action = next(a for a in REGISTRY if a.id == "export-city")
        got = build_cmd(ctx, action, dict(city="ALL", out="", bank="yes"))[0]
        self.assertIn(ctx.d2_levels, got)
        self.assertIn("--all", got)
        self.assertNotIn("--no-bank", got)

    def test_export_city_no_bank(self):
        ctx = make_ctx()
        action = next(a for a in REGISTRY if a.id == "export-city")
        got = build_cmd(ctx, action, dict(city="HAVANA", out="", bank="no"))[0]
        self.assertIn("--no-bank", got)

    def test_selftest_three_commands(self):
        ctx = make_ctx()
        action = next(a for a in REGISTRY if a.id == "selftest")
        got = build_cmd(ctx, action)
        self.assertEqual(len(got), 3)
        for argv, name in zip(got, ("exportd2.py", "pages1.py", "cosmetics1.py")):
            self.assertEqual(argv[1], os.path.join(ctx.tools_car, name))
            self.assertIn("--selftest", argv)

    def test_bake_bank_generates_missing_scripts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as bank:
            with open(os.path.join(bank, "bank.json"), "w") as handle:
                handle.write("{}")
            ctx = make_ctx(d2=None)
            ctx = Ctx(**{**ctx.__dict__, "bank": bank})
            action = next(a for a in REGISTRY if a.id == "bake-bank")
            cmds = build_cmd(ctx, action)
            self.assertEqual(len(cmds), 2)
            self.assertIn("make_write_scripts.py", cmds[0][1])
            self.assertIn("rebake.bat", cmds[1][-1])

    def test_bank_wizard_without_bank(self):
        ctx = make_ctx()
        action = next(a for a in REGISTRY if a.id == "bank-wizard")
        cmds = build_cmd(ctx, action)
        self.assertEqual(len(cmds), 1)
        self.assertIn("make_wizard.bat", cmds[0][-1])

    def test_url_target(self):
        ctx = make_ctx()
        action = next(a for a in REGISTRY if a.id == "link-github")
        self.assertEqual(build_cmd(ctx, action),
                         [["https://github.com/Njurse/JERICHO"]])


class PathTests(unittest.TestCase):
    def test_find_banks_temp_tree(self):
        with tempfile.TemporaryDirectory() as repo:
            roots = (
                os.path.join(repo, *T.split("/"), "out", "basebank", "TEST1"),
                os.path.join(repo, *T.split("/"), "out", "exportd2", "CITY", "bank"),
                os.path.join(repo, "JERICHO", "MODS", "somemod", "banks", "MY"),
            )
            for folder in roots:
                os.makedirs(folder)
                with open(os.path.join(folder, "bank.json"), "w") as handle:
                    handle.write("{}")
            found = dict(paths.find_banks(repo))
            self.assertEqual(found["TEST1 (basebank)"], roots[0])
            self.assertEqual(found["CITY (exportd2)"], roots[1])
            self.assertEqual(found["MY (somemod)"], roots[2])

    def test_repo_root_marker(self):
        self.assertTrue(os.path.isfile(os.path.join(REPO, *paths.MARKER.split("/"))))


class SettingsTests(unittest.TestCase):
    def test_round_trip_and_corrupt_json(self):
        with tempfile.TemporaryDirectory() as repo:
            target = settings.path(repo)
            os.makedirs(os.path.dirname(target))
            with open(target, "w") as handle:
                handle.write("{not json")
            self.assertEqual(settings.load(repo)["city"], "CHICAGO")
            self.assertTrue(settings.save(repo, {"city": "RIO", "show_advanced": True}))
            data = settings.load(repo)
            self.assertEqual(data["city"], "RIO")
            self.assertTrue(data["show_advanced"])
            self.assertEqual(data["docs_url"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
