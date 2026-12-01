"""Tests for bonus_car.py and the bake's bonus-car plumbing (no game data needed)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))

import bake         # noqa: E402
import bonus_car    # noqa: E402
import fourbpp      # noqa: E402

RAMP = [(12.0, (64, 1, 1)), (60.0, (138, 36, 33)), (120.0, (208, 90, 92)), (156.0, (223, 134, 134))]


def entry(rows):
    """A page entry with the given CLUT rows (lists of 16 RGB) and a dummy stream."""
    out = struct.pack("<i", len(rows))
    for r in rows:
        out += fourbpp.rgb_to_clut(r)
    return out + b"\x00" * 16


class RampTests(unittest.TestCase):
    def test_ramp_is_clamped_and_interpolated(self):
        self.assertEqual(bonus_car.ramp_colour(RAMP, 0), (64, 1, 1))
        self.assertEqual(bonus_car.ramp_colour(RAMP, 999), (223, 134, 134))
        mid = bonus_car.ramp_colour(RAMP, 36.0)
        self.assertTrue(64 < mid[0] < 138)

    def test_body_paint_is_blue_grey_only(self):
        self.assertTrue(bonus_car.is_body_paint((96, 96, 120)))      # hood navy
        self.assertFalse(bonus_car.is_body_paint((200, 200, 200)))   # chrome / plate
        self.assertFalse(bonus_car.is_body_paint((248, 136, 0)))     # orange lamp
        self.assertFalse(bonus_car.is_body_paint((8, 8, 8)))         # tyre black

    def test_recolour_keeps_index_zero_glass_and_neutrals(self):
        body = [(0, 0, 0)] + [(96, 96, 120)] * 3 + [(200, 200, 200)] * 12
        rows = [body] * 26
        new, changed = bonus_car.recolour_entry(entry(rows), RAMP, 53)
        self.assertGreater(changed, 0)
        old_rows = [new[4 + i * 32:4 + i * 32 + 32] for i in range(26)]
        base = entry(rows)
        for i in (0, 24, 25):    # row 24/25 are glass on set 53: byte for byte untouched
            if i in (24, 25):
                self.assertEqual(old_rows[i], base[4 + i * 32:4 + i * 32 + 32])
        row0 = fourbpp.clut_rgb(old_rows[0])
        self.assertEqual(row0[0], (0, 0, 0))            # transparent key survives
        self.assertGreater(row0[1][0], row0[1][2])      # body is now red-dominant
        self.assertEqual(row0[5], (200, 200, 200))      # chrome untouched

    def test_side_rows_are_lifted_not_black(self):
        dark = [(0, 0, 0)] + [(24, 24, 24)] * 15
        rows = [dark] * 26
        new, _ = bonus_car.recolour_entry(entry(rows), RAMP, 53)
        row12 = fourbpp.clut_rgb(new[4 + 12 * 32:4 + 13 * 32])
        self.assertGreater(row12[1][0], 60)


class BonusPlumbingTests(unittest.TestCase):
    def test_beta_miami_carries_the_buick_by_default(self):
        self.assertEqual(bake.bonus_request("BETAMIAMI"), {"REDBUICK": None})
        self.assertEqual(bake.bonus_request("MIAMI"), {})

    def test_flags(self):
        self.assertEqual(bake.bonus_request("BETAMIAMI", no_bonus=True), {})
        self.assertEqual(bake.bonus_request("MIAMI", "redbuick:11"), {"REDBUICK": 11})
        self.assertEqual(bake.bonus_request("MIAMI", "REDBUICK"), {"REDBUICK": None})

    def test_missing_art_skips_instead_of_failing(self):
        items = [{"pool_index": m, "geom": None, "scale": 1.0} for m in range(bake.MAX_CAR_MODELS)]
        done = bake.add_bonus_cars(items, "BETAMIAMI", "/nonexistent/DRIVER/LEVELS")
        self.assertEqual(done, [])
        self.assertTrue(all(it["geom"] is None for it in items))


if __name__ == "__main__":
    unittest.main()
