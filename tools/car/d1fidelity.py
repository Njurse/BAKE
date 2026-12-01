#!/usr/bin/env python3
"""d1fidelity.py - compare each BAKED Driver 1 car with the retail car it came from.

The bake's own self-check only proves a blob re-reads cleanly. This answers the
other question: what did the baked car lose or invent relative to the original?
It reads the retail level (--levels) and the baked <CITY>.LEV/.LCF (--baked),
and for every car slot reports, per axis:

    geometry   vertex count, poly count by kind (flat F3/F4 included)
    damage     damaged block length, vertices actually moved, dent table (208)
    LOD        whether the low model is D1's own or the clean repeated
    textures   texture sets used vs the engine's shared civ_clut row pool (120)
    colours    D1's paint variants per car vs what the baked pallet carries
    wheels     wheel segment (200) entries
    sound      per-model sound bank (201) and siren flag (202)
    cosmetics  .LCF record present, colBox against the baked body's bbox

Each finding is FAIL (the bake lost or corrupted something it should carry),
WARN (a known fidelity gap) or INFO. Exit status 1 when any FAIL is present.

Usage:
    python d1fidelity.py --levels DRIVER/LEVELS --baked D1CARS [--city MIAMI ...]
    python d1fidelity.py --levels DRIVER/LEVELS --bake-temp      # bake first
    python d1fidelity.py --selftest

Nothing is written into --levels or --baked. Measured, not asserted: every
number is read back from the files.
"""

import argparse
import collections
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "common"))

import lev1          # noqa: E402
import d1pool        # noqa: E402
import pages1        # noqa: E402
import bake          # noqa: E402
import scalemodels   # noqa: E402

CITIES = ("MIAMI", "FRISCO", "LA", "NEWYORK")
# The engine allocates a civ_clut row per (city, set) from a shared pool (cars.c
# CarAllocSetRow; cars.h CIV_CLUT_ROWS 128, rows 8..127). Measured in the repo,
# not assumed: the older "8 rows per city" limit in docs/DRIVER1.md section 7 and
# carhacks/docs/PALETTES.md no longer applies to guest cities.
CIV_POOL_ROWS = 120            # CIV_CLUT_ROWS - CIV_CLUT_IMPORT_ROW
MAX_SET = 127                  # sSetRow[city][128]: a set number must be < 128
PAINT_COLUMNS = 5              # palette 0..4 (civ_clut columns 1..5)
LUMP_SOUNDS = 201
LUMP_DENTING = 208

FAIL, WARN, INFO = "FAIL", "WARN", "INFO"


def segments(blob):
    """{type: (body_offset, size)} of the baked DATA1 segments."""
    data1 = struct.unpack_from("<I", blob, 8)[0]
    off = data1 + 8
    out = {}
    while off + 8 <= len(blob):
        t, s = struct.unpack_from("<ii", blob, off)
        if t == 0xFF or s < 0 or off + 8 + s > len(blob) or (t == 0 and s == 0):
            break
        out.setdefault(t, (off + 8, s))
        off += 8 + ((s + 3) & ~3)
    return out


def baked_model(blob, body, slot, which):
    """Decode one variant ('clean'/'damaged'/'low') of a baked slot, or None."""
    c, d, l = struct.unpack_from("<3i", blob, body + 4 + slot * 12)
    ofs = {"clean": c, "damaged": d, "low": l}[which]
    if c == -1 or ofs == -1:
        return None
    at = body + 164 + ofs
    if which == "damaged":
        return lev1.decode_model(blob, at, polys_from=body + 164 + c)
    return lev1.decode_model(blob, at)


def kinds(model):
    return collections.Counter(p.kind for p in model.polys)


def moved_vertices(clean, damaged, scale=1.0):
    """How many damaged vertices differ from the clean ones (after scale)."""
    n = 0
    for a, b in zip(clean.vertices, damaged.vertices):
        if max(abs(a[i] * scale - b[i] * scale) for i in range(3)) > 1.0:
            n += 1
    return n


def source_cars(levels_dir, city):
    """[(source slot, {variant: Model})] for the cars the bake would keep."""
    blob = open(os.path.join(levels_dir, d1pool.source_file(city, levels_dir) + ".LEV"), "rb").read()
    out = []
    for m, variants in lev1.car_models(blob):
        clean = variants.get("clean")
        if clean is None or not clean.vertices:
            continue
        bb = clean.bbox()
        if bb is None or (bb[5] - bb[2]) < d1pool.MIN_LENGTH_RAW:
            continue
        out.append((m, variants))
    return blob, out


def source_variants(src_blob, model):
    """Distinct D1 colour variants (pallet `palette` values) over a car's sets."""
    got = pages1.pallet_lump(src_blob)
    if not got:
        return 0
    _t, recs = pages1.parse_pallet(got[0], got[1])
    sets = {p.texture_set for p in model.polys if p.kind in ("FT3", "FT4", "GT3", "GT4")}
    pal = {r["palette"] for r in recs if r["tpageindex"] in sets}
    return len(pal)


def baked_pallet(blob, segs):
    """[(palette, texnum, tpageindex)] from the baked LUMP_PALLET (D2 shape)."""
    if bake.LUMP_PALLET not in segs:
        return []
    body, size = segs[bake.LUMP_PALLET]
    end = body + size
    q = body + 4
    out = []
    while q + 16 <= end:
        palette, texnum, tpage, clut = struct.unpack_from("<iiii", blob, q)
        if palette == -1:
            break
        q += 16
        if clut == -1:
            q += 32
        out.append((palette, texnum, tpage))
    return out


def per_model_block(blob, segs, lump, header_ints):
    """Offsets table of a per-model segment: lump -> [offset or -1] * 13."""
    if lump not in segs:
        return None
    body, size = segs[lump]
    if size < 4 * (header_ints + 13):
        return None
    return list(struct.unpack_from("<13i", blob, body + 4 * header_ints))


def baked_pallet_rows(blob, segs):
    """[(texnum, tpageindex, 32-byte CLUT)] of the INLINE records of the baked pallet."""
    if bake.LUMP_PALLET not in segs:
        return []
    body, size = segs[bake.LUMP_PALLET]
    end = body + size
    q = body + 4
    out = []
    while q + 16 <= end:
        palette, texnum, tpage, clut = struct.unpack_from("<iiii", blob, q)
        if palette == -1:
            break
        q += 16
        row = None
        if clut == -1:
            row = blob[q:q + 32]
            q += 32
        out.append((texnum, tpage, row))
    return out


def red_entries(rows, sets):
    """How many CLUT entries on these sets are clearly red (r >= 1.4 g and 1.4 b)."""
    n = 0
    for _tex, tpage, row in rows:
        if tpage not in sets or row is None:
            continue
        for i in range(1, 16):
            v = struct.unpack_from("<H", row, i * 2)[0]
            r, g, b = (v & 31), (v >> 5) & 31, (v >> 10) & 31
            if r >= 6 and r >= 1.4 * g and r >= 1.4 * b:
                n += 1
    return n


def check_bonus(levels_dir, city, blob, body, segs, mapping, lcf, dent, snd, add):
    """Bonus cars: baked slots no source car maps to. Each is checked against the
    retail car it was built from (the red Buick = retail MIAMI model 5)."""
    import bonus_car
    extra = [d for d in range(bake.MAX_CAR_MODELS)
             if d not in mapping.values() and baked_model(blob, body, d, "clean") is not None]
    sets_out = set()
    ref = None
    mp = os.path.join(levels_dir, bonus_car.REF_LEVEL + ".LEV")
    if os.path.isfile(mp):
        for m, variants in lev1.car_models(open(mp, "rb").read()):
            if m == bonus_car.REF_MODEL:
                ref = variants
    rows = baked_pallet_rows(blob, segs)
    for dst in extra:
        tag = "slot %d (bonus car)" % dst
        bc = baked_model(blob, body, dst, "clean")
        bd = baked_model(blob, body, dst, "damaged")
        if ref is None or ref.get("clean") is None:
            add(WARN, tag, "geometry", "no retail %s model %d to compare the bonus car with"
                % (bonus_car.REF_LEVEL, bonus_car.REF_MODEL))
        else:
            sc = ref["clean"]
            if (len(bc.vertices), len(bc.polys)) != (len(sc.vertices), len(sc.polys)):
                add(FAIL, tag, "geometry", "%d verts / %d polys, retail has %d / %d"
                    % (len(bc.vertices), len(bc.polys), len(sc.vertices), len(sc.polys)))
            else:
                add(INFO, tag, "geometry", "%d verts, %d polys = retail %s model %d"
                    % (len(bc.vertices), len(bc.polys), bonus_car.REF_LEVEL, bonus_car.REF_MODEL))
            sd = ref.get("damaged")
            smoved = moved_vertices(sc, sd, d1pool.SCALE) if sd else 0
            bmoved = moved_vertices(bc, bd) if bd is not None else 0
            lvl = INFO if bmoved >= smoved else WARN
            add(lvl, tag, "damage", "dented vertices: D1 %d, baked %d" % (smoved, bmoved))
        sets = {p.texture_set for p in bc.polys if p.kind in ("FT3", "FT4", "GT3", "GT4")}
        sets_out |= sets
        red = red_entries(rows, sets)
        if red:
            add(INFO, tag, "colours", "%d body CLUT entries are red (the retail car has none): "
                "painted from the PC redcar.bmp ramp" % red)
        else:
            add(WARN, tag, "colours", "no red CLUT entries: the bonus car is not red")
        if dent is None or dent[dst] in (-1, 0):
            add(WARN, tag, "damage", "no dent block for this model")
        if snd is None or snd[dst] == -1:
            add(WARN, tag, "sound", "no sound bank for this model")
        if lcf is not None:
            rec = lcf[dst]
            colbox = struct.unpack_from("<3h", rec, 212)
            if not any(colbox):
                add(FAIL, tag, "cosmetics", "the .LCF record for this slot is empty")
            else:
                add(INFO, tag, "cosmetics", "colBox %s, wheel placement from the body's own box "
                    "on a Driver 2 donor (D1 has no such data)" % (colbox,))
    return sets_out


def check_city(levels_dir, baked_dir, city, partial=False):
    findings = []

    def add(level, slot, axis, msg):
        # A temp bake runs bake.py only: the .LCF and the sounds are written by
        # later steps, so their absence there is expected, not a defect.
        if partial and axis in ("cosmetics", "sound") and level in (FAIL, WARN):
            level, msg = INFO, msg + " [not in a --bake-temp run]"
        findings.append((level, slot, axis, msg))

    lev_path = os.path.join(baked_dir, city + ".LEV")
    if not os.path.isfile(lev_path):
        add(FAIL, "-", "file", "%s is missing - bake it first" % lev_path)
        return findings
    blob = open(lev_path, "rb").read()
    segs = segments(blob)
    got = scalemodels.d2_car_lump(blob)
    if not got:
        add(FAIL, "-", "geometry", "no car-models segment in %s" % lev_path)
        return findings
    body, _size = got

    src_blob, cars = source_cars(levels_dir, city)
    src_slots = [m for m, _v in cars]
    dst_slots = bake.destination_slots(city, src_slots)
    mapping = dict(zip(src_slots, dst_slots))

    pallet = baked_pallet(blob, segs)
    dent = per_model_block(blob, segs, LUMP_DENTING, 2)
    snd = per_model_block(blob, segs, LUMP_SOUNDS, 2)
    siren = None
    if bake.LUMP_CAR_SIRENS in segs:
        sb, ss = segs[bake.LUMP_CAR_SIRENS]
        siren = list(blob[sb:sb + min(13, ss)])

    # wheel segment
    if bake.LUMP_CAR_WHEELS not in segs:
        add(WARN, "-", "wheels", "no wheel segment (200): cars wear the host level's wheels")
    else:
        wb, _ws = segs[bake.LUMP_CAR_WHEELS]
        n = struct.unpack_from("<i", blob, wb)[0]
        have = sum(1 for i in range(n)
                   if struct.unpack_from("<i", blob, wb + 4 + 4 * i)[0] != -1)
        add(INFO, "-", "wheels", "wheel segment carries %d of 3 variants (clean/damaged/fast); "
            "art comes from %s for every city" % (have, bake.WHEEL_SOURCE_CITY))

    lcf = None
    lcf_path = os.path.join(baked_dir, city + ".LCF")
    if os.path.isfile(lcf_path):
        try:
            import cosmetics1
            lcf = cosmetics1.parse_lcf(open(lcf_path, "rb").read())
        except Exception as e:      # reported, not fatal
            add(FAIL, "-", "cosmetics", "%s.LCF does not parse: %s" % (city, e))
    else:
        add(FAIL, "-", "cosmetics", "%s.LCF is missing: no lights, wheel placement or handling" % city)

    all_sets = set()
    for src_slot, variants in cars:
        dst = mapping[src_slot]
        tag = "slot %d (D1 model %d)" % (dst, src_slot)
        sc = variants["clean"]
        bc = baked_model(blob, body, dst, "clean")
        if bc is None:
            add(FAIL, tag, "geometry", "car missing from the baked blob")
            continue

        # geometry
        if len(bc.vertices) != len(sc.vertices):
            add(FAIL, tag, "geometry", "vertices %d -> %d" % (len(sc.vertices), len(bc.vertices)))
        sk, bk = kinds(sc), kinds(bc)
        sflat = sk.get("F3", 0) + sk.get("F4", 0)
        if len(bc.polys) != len(sc.polys):
            add(FAIL, tag, "geometry", "polys %d -> %d (source %s)"
                % (len(sc.polys), len(bc.polys), dict(sk)))
        else:
            add(INFO, tag, "geometry", "%d verts, %d polys kept (%d flat F3/F4 polys, written as flat records)" % (len(bc.vertices), len(bc.polys), sflat))
        if bc.errors:
            add(FAIL, tag, "geometry", "%d poly decode errors" % len(bc.errors))
        zero = sum(1 for p in bc.polys
                   if p.kind in ("FT3", "FT4", "GT3", "GT4") and p.texture_set == 0)
        if zero:
            add(FAIL, tag, "textures", "%d polys on texture_set 0 (never paged in)" % zero)

        # damage
        sd, bd = variants.get("damaged"), baked_model(blob, body, dst, "damaged")
        if bd is None:
            add(FAIL, tag, "damage", "no damaged block")
        else:
            if len(bd.vertices) != len(bc.vertices):
                add(FAIL, tag, "damage", "damaged has %d verts, clean %d: dents would "
                    "land on the wrong vertices" % (len(bd.vertices), len(bc.vertices)))
            smoved = moved_vertices(sc, sd, d1pool.SCALE) if sd else 0
            bmoved = moved_vertices(bc, bd)
            if bmoved == 0:
                add(WARN, tag, "damage", "damaged mesh equals clean: the car cannot visibly dent")
            elif sd and bmoved < smoved:
                add(WARN, tag, "damage", "baked dent moves %d vertices, D1's moves %d"
                    % (bmoved, smoved))
            else:
                add(INFO, tag, "damage", "dented vertices: D1 %d, baked %d" % (smoved, bmoved))
        if dent is None:
            add(WARN, tag, "damage", "no dent table (208): the engine gives an import no "
                "zone table at all")
        elif dent[dst] in (-1, 0):
            add(WARN, tag, "damage", "no dent block for this model")

        # LOD
        sl, bl = variants.get("low"), baked_model(blob, body, dst, "low")
        if bl is not None and len(bl.vertices) == len(bc.vertices):
            add(INFO, tag, "lod", "low model repeats the clean mesh%s"
                % (" (D1 has its own %d-vert low)" % len(sl.vertices) if sl else
                   " (D1 has no low model for this slot either)"))
        elif bl is not None:
            add(INFO, tag, "lod", "low model has %d verts" % len(bl.vertices))

        # textures / palette rows
        sets = {p.texture_set for p in bc.polys if p.kind in ("FT3", "FT4", "GT3", "GT4")}
        all_sets |= sets
        if sets and max(sets) > MAX_SET:
            add(FAIL, tag, "textures", "set %d is past the engine's 128-entry row table" % max(sets))

        # colours
        svar = source_variants(src_blob, sc)
        mine = {p for p in pallet if p[2] in sets}
        bvar = len({p[0] for p in mine})
        if bvar < min(svar, PAINT_COLUMNS):
            add(WARN, tag, "colours", "D1 has %d colour variants, baked car has %d" % (svar, bvar))
        else:
            add(INFO, tag, "colours", "colour variants: D1 %d, baked %d%s"
                % (svar, bvar, " (capped at %d paint columns)" % PAINT_COLUMNS
                   if svar > PAINT_COLUMNS else ""))

        # sound / siren
        if snd is None:
            add(WARN, tag, "sound", "no sound segment (201): the host's engine sound plays")
        elif snd[dst] == -1:
            add(WARN, tag, "sound", "no sound bank for this model")
        if siren and dst in bake.COP_DEST_MODELS.get(city, ()) and not siren[dst]:
            add(FAIL, tag, "sound", "cop model without a siren flag")

        # cosmetics
        if lcf is not None:
            rec = lcf[dst]
            colbox = struct.unpack_from("<3h", rec, 212)
            bb = bc.bbox()
            half = ((bb[3] - bb[0]) // 2, (bb[4] - bb[1]) // 2, (bb[5] - bb[2]) // 2)
            bad = [i for i in range(3) if half[i] and abs(abs(colbox[i]) - half[i]) > 0.25 * half[i]]
            if bad:
                add(WARN, tag, "cosmetics", "colBox %s vs body half-extents %s" % (colbox, half))
            add(INFO, tag, "cosmetics", "lights/handling derived from a Driver 2 donor car "
                "(D1 has no such data)")

    all_sets |= check_bonus(levels_dir, city, blob, body, segs, mapping, lcf, dent, snd, add)

    # city-wide
    # one pool row per (city, set); the pool is shared by every guest city held at once
    level = WARN if len(all_sets) > CIV_POOL_ROWS else INFO
    add(level, "-", "textures", "city needs %d civ_clut pool rows of the engine's shared %d "
        "(one per texture set; D1 cities are measured at 11-13)" % (len(all_sets), CIV_POOL_ROWS))
    return findings


def selftest():
    """Synthetic checks of the pure helpers (no game data needed)."""
    class M:
        def __init__(self, v):
            self.vertices = v
    assert moved_vertices(M([(0, 0, 0), (10, 0, 0)]), M([(0, 0, 0), (12, 0, 0)])) == 1
    assert moved_vertices(M([(0, 0, 0)]), M([(0, 0, 0)])) == 0
    blob = (struct.pack("<II", 37, 0) + struct.pack("<I", 16) + b"\0" * 4
            + b"\0" * 8                                   # DATA1 container header
            + struct.pack("<ii", 28, 4) + b"\0" * 4
            + struct.pack("<ii", 202, 4) + b"\1\0\0\0" + b"\0" * 16)
    segs = segments(blob)
    assert 28 in segs and 202 in segs, segs
    print("selftest ok")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--levels", help="retail DRIVER/LEVELS")
    ap.add_argument("--baked", help="folder with <CITY>.LEV/.LCF (D1CARS)")
    ap.add_argument("--city", action="append", help="repeatable; default the four retail cities")
    ap.add_argument("--bake-temp", action="store_true",
                    help="bake the cities into a temp folder first (no sounds/LCF)")
    ap.add_argument("--quiet", action="store_true", help="hide INFO lines")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.levels:
        ap.error("--levels is required")
    cities = args.city or list(CITIES)

    baked = args.baked
    if args.bake_temp or not baked:
        baked = tempfile.mkdtemp(prefix="d1fid_")
        for c in cities:
            subprocess.run([sys.executable, os.path.join(HERE, "bake.py"), "--levels", args.levels,
                            "--city", c, "--out", baked, "--pool",
                            os.path.join(HERE, "out", "pool.json")],
                           check=True, stdout=subprocess.DEVNULL)
        print("(baked into %s; no sounds or .LCF in a temp bake)" % baked)

    counts = collections.Counter()
    for city in cities:
        print("== %s" % city)
        for level, slot, axis, msg in check_city(args.levels, baked, city, partial=args.bake_temp or not args.baked):
            counts[level] += 1
            if level == INFO and args.quiet:
                continue
            print("  %-4s %-22s %-9s %s" % (level, slot, axis, msg))
    print("\n%d FAIL, %d WARN, %d INFO" % (counts[FAIL], counts[WARN], counts[INFO]))
    return 1 if counts[FAIL] else 0


if __name__ == "__main__":
    sys.exit(main())
