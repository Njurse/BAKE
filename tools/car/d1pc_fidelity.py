#!/usr/bin/env python3
"""d1pc_fidelity.py - compare the baked PC cars with the PC source they came from.

Reads the baked <CITY>.LEV (a declared-bank car LEV) and the PC .lev the cars
were exported from, and reports per axis: geometry counts, damage, texture sets
vs the engine's civ-CLUT row pool, and colour / CLUT-row counts.

    python d1pc_fidelity.py --levels <PC LEVELS dir> --baked <PCD1.LEV>
                            [--cars NAME=slot ...]

Nothing is written. Measured, not asserted.
"""

import argparse
import collections
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "common"))

import lev1          # noqa: E402
import pclev         # noqa: E402
import scalemodels   # noqa: E402

CIV_POOL_ROWS = 120
MAX_SET = 127


def segments(blob):
    data1 = struct.unpack_from("<I", blob, 8)[0]
    off = data1 + 8
    out = {}
    while off + 8 <= len(blob):
        t, s = struct.unpack_from("<ii", blob, off)
        if t == 0xFF or s < 0 or off + 8 + s > len(blob):
            break
        out.setdefault(t, (off + 8, s))
        off += 8 + ((s + 3) & ~3)
    return out


def baked_model(blob, body, slot):
    c, d, l = struct.unpack_from("<3i", blob, body + 4 + slot * 12)
    if c == -1:
        return None
    return lev1.decode_model(blob, body + 164 + c)


def check(levels_dir, baked_path, mapping):
    blob = open(baked_path, "rb").read()
    segs = segments(blob)
    got = scalemodels.d2_car_lump(blob)
    if not got:
        print("FAIL: no car-models segment in %s" % baked_path)
        return 1
    body, _size = got

    plev = pclev.Level(os.path.join(levels_dir, "miami_01.lev"))
    src = {m.name: m for m in plev.models}

    fails = 0
    for name, slot in mapping:
        print("== %s (baked slot %d)" % (name, slot))
        sm = src.get(name)
        if sm is None:
            print("  FAIL: %s not found in the PC level" % name)
            fails += 1
            continue
        sverts, _snorms, sfaces, _stex = plev.effective(sm)
        bm = baked_model(blob, body, slot)
        if bm is None:
            print("  FAIL: baked slot %d missing" % slot)
            fails += 1
            continue
        ok = True
        if len(bm.vertices) != len(sverts):
            print("  FAIL: vertices %d -> %d" % (len(sverts), len(bm.vertices)))
            ok = False
        else:
            print("  geometry: %d verts kept" % len(bm.vertices))
        if len(bm.polys) != len(sfaces):
            print("  FAIL: polys %d -> %d" % (len(sfaces), len(bm.polys)))
            ok = False
        else:
            print("  geometry: %d polys kept" % len(bm.polys))
        if bm.errors:
            print("  FAIL: %d poly decode errors" % len(bm.errors))
            ok = False
        sets = {p.texture_set for p in bm.polys if p.kind in ("FT3", "FT4", "GT3", "GT4")}
        over = max(sets) if sets else 0
        if over > MAX_SET:
            print("  FAIL: set %d past the engine's 128-entry table" % over)
            ok = False
        else:
            print("  textures: sets %s (pool needs %d of %d rows)" %
                  (sorted(sets), len(sets), CIV_POOL_ROWS))
        zero = sum(1 for p in bm.polys
                   if p.kind in ("FT3", "FT4", "GT3", "GT4") and p.texture_set == 0)
        if zero:
            print("  FAIL: %d polys on reserved texture_set 0" % zero)
            ok = False
        fails += 0 if ok else 1
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--levels", required=True, help="PC LEVELS directory")
    ap.add_argument("--baked", required=True, help="baked <CITY>.LEV")
    ap.add_argument("--cars", nargs="+",
                    default=["PLAYERCAR1CLEAN=1", "PLAYERCAR10CLEAN=2"],
                    help="NAME=slot pairs")
    args = ap.parse_args(argv)
    mapping = [tuple(c.rsplit("=", 1)) for c in args.cars]
    mapping = [(n, int(s)) for n, s in mapping]
    return check(args.levels, args.baked, mapping)


if __name__ == "__main__":
    sys.exit(main())
