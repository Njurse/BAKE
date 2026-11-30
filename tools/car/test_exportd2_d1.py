#!/usr/bin/env python3
"""exportd2 on Driver 1 levels: the colour variants and, with game data, a
whole FRISCO export.

    python -m unittest test_exportd2_d1 -v
"""
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import exportd2
import pages1

REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", "..", ".."))
D1_LEVELS = os.path.join(REPO, "src_rebuild", "bin", "Release_dev", "DRIVER",
                         "LEVELS")
FRISCO = os.path.join(D1_LEVELS, "FRISCO.LEV")


def _row(word):
    return struct.pack("<16H", *([word] * 16))


class VariantPages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_each_palette_replaces_only_its_own_texture_rows(self):
        # two textures side by side; palette 0 recolours texture 1 only
        red, green, blue = 0x001F, 0x03E0, 0x7C00
        rows = [_row(red), _row(red)]
        idx = bytes(65536)
        dets = [{"x": 0, "y": 0, "width": 128, "height": 256, "name": "A"},
                {"x": 128, "y": 0, "width": 128, "height": 256, "name": "B"}]
        recs = [{"tpageindex": 67, "palette": 0, "texnum": 1,
                 "clut": _row(green)},
                {"tpageindex": 67, "palette": 1, "texnum": 0,
                 "clut": _row(blue)},
                {"tpageindex": 68, "palette": 0, "texnum": 0,
                 "clut": _row(blue)}]
        got = exportd2.d1_variant_pages(self.tmp, "PAGE_67.png", 67, rows, idx,
                                        dets, recs, set())
        self.assertEqual(sorted(got["paints"]), ["palette0", "palette1"])
        self.assertEqual(got["paints"]["palette0"],
                         {"image": "PAGE_67_palette0.png"})
        from PIL import Image
        im = Image.open(os.path.join(self.tmp, "PAGE_67_palette0.png"))
        self.assertEqual(im.getpixel((10, 10))[:3], (248, 0, 0))     # A: page row
        self.assertEqual(im.getpixel((200, 10))[:3], (0, 248, 0))    # B: palette 0
        im = Image.open(os.path.join(self.tmp, "PAGE_67_palette1.png"))
        self.assertEqual(im.getpixel((10, 10))[:3], (0, 0, 248))
        self.assertEqual(im.getpixel((200, 10))[:3], (248, 0, 0))

    def test_no_records_no_paints(self):
        self.assertIsNone(exportd2.d1_variant_pages(
            self.tmp, "PAGE_3.png", 3, [_row(0)], bytes(65536), [], [], set()))


@unittest.skipUnless(os.path.isfile(FRISCO), "no Driver 1 FRISCO.LEV")
class FriscoExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp()
        cls.entry = exportd2.export_one(FRISCO, cls.out, None,
                                        ["clean", "damaged", "low"], False)
        cls.dir = os.path.join(cls.out, "FRISCO")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out, ignore_errors=True)

    def test_cars_land_on_d2_slots(self):
        with open(os.path.join(self.dir, "bank.json")) as f:
            order = json.load(f)["declare"]["order"]
        slots = [o["slot"] for o in order]
        self.assertEqual(len(slots), 7)
        self.assertFalse(set(slots) & {0, 5, 6, 7})

    def test_d1_scale_and_source(self):
        with open(os.path.join(self.dir, "bank.json")) as f:
            donor = json.load(f)["declare"]["donor"]
        self.assertEqual(donor["source"], "driver1")
        self.assertAlmostEqual(donor["obj_scale"], 2048.0 / 3000.0)

    def test_paints_are_the_level_palette_rows(self):
        with open(os.path.join(self.dir, "cars", "FRISCO_model1",
                               "handling.json")) as f:
            tex = json.load(f)["textures"]["67"]
        self.assertEqual(sorted(tex["paints"]),
                         ["palette0", "palette1", "palette2", "palette3"])
        for spec in tex["paints"].values():
            self.assertTrue(os.path.isfile(os.path.normpath(os.path.join(
                self.dir, "cars", "FRISCO_model1", spec["image"]))))

    def test_wheel_page_is_not_set_zero(self):
        with open(os.path.join(self.dir, "cars", "FRISCO_model0",
                               "handling.json")) as f:
            wheels = json.load(f).get("wheels") or {}
        self.assertTrue(wheels)
        self.assertTrue(all(w["set"] != 0 for w in wheels.values()))


if __name__ == "__main__":
    unittest.main()
