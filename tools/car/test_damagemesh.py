"""damagemesh: a one-sided fascia dent is mirrored; Driver 1's own dents are kept."""
import unittest

import damagemesh


class MirrorTest(unittest.TestCase):
    def setUp(self):
        # front fascia (z -300) both sides, rear fascia both sides, a door (z 0)
        self.clean = [(50, 0, -300), (-50, 0, -300),     # 0,1 front
                      (50, 0, 300), (-50, 0, 300),       # 2,3 rear
                      (60, 10, 0), (-60, 10, 0),         # 4,5 door band
                      (0, 20, -300)]                     # 6 centre line

    def test_front_dent_copied_to_clean_side_mirrored(self):
        dam = list(self.clean)
        dam[0] = (40, -6, -280)                          # only the +x front corner dented
        out, n = damagemesh.mirror_fascia(self.clean, dam)
        self.assertEqual(n, 1)
        self.assertEqual(out[1], (-50 + 10, 0 - 6, -300 + 20))   # dx flips, dy/dz keep
        self.assertEqual(out[0], dam[0])

    def test_existing_dents_both_sides_kept(self):
        dam = list(self.clean)
        dam[0] = (40, -6, -280)
        dam[1] = (-45, -2, -290)
        out, n = damagemesh.mirror_fascia(self.clean, dam)
        self.assertEqual(n, 0)
        self.assertEqual(out, dam)

    def test_door_band_and_centre_line_untouched(self):
        dam = list(self.clean)
        dam[4] = (50, 10, 0)
        dam[6] = (0, 20, -290)
        out, n = damagemesh.mirror_fascia(self.clean, dam)
        self.assertEqual(n, 0)
        self.assertEqual(out[5], self.clean[5])

    def test_rear_mirrors_too(self):
        dam = list(self.clean)
        dam[3] = (-40, 0, 290)
        out, n = damagemesh.mirror_fascia(self.clean, dam)
        self.assertEqual(n, 1)
        self.assertEqual(out[2], (50 - 10, 0, 300 - 10))

    def test_length_mismatch_returns_damaged_unchanged(self):
        out, n = damagemesh.mirror_fascia(self.clean, self.clean[:3])
        self.assertEqual((out, n), (self.clean[:3], 0))


if __name__ == "__main__":
    unittest.main()
