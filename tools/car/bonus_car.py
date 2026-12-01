#!/usr/bin/env python3
"""bonus_car.py - the red Buick: Driver 1's hero car in its true red, as a bonus car.

WHICH CAR. The MilkShape OBJ in DRIVERPC/Levels/redbuick (127 vertices, 250 faces,
material "27") lines up with retail model 5 of MIAMI / IVIEW / TRAIN (126 vertices,
texture sets 27, 31 and 53) far better than with any other D1 body: after
normalising size and centre the vertex-to-nearest-vertex error is 0.0009 against
0.004 for the next best body, and only a y mirror matches. That is the hero car.

WHY NOT THE OBJ. Its texture (redcar.bmp) is ONE 256x256 page, but the car's polys
come from three retail pages and the OBJ merged them under one material: 67 of its
250 polys land on pure-black texels of redcar.bmp (the sides). The OBJ + bmp cannot
be baked as a finished car, so this uses what IS complete:

  geometry   retail MIAMI model 5 itself - the exact mesh, UVs, normals and Driver 1's
             own dented vertices, so it keeps the D1 -> D2 bake scale and the dent
             work already done for every D1 car.
  pages      MIAMI's sets 27, 31 and 53 as the car's own pages (a pseudo-level named
             REDBUICK), with the body's blue-grey CLUT entries re-painted RED.
  colour     the red is not invented: the ramp (dark -> light red, by luminance) is
             measured from the red texels of redcar.bmp, the original PC texture, so
             a body entry of a given brightness becomes the PC car's red of the same
             brightness. Chrome, glass, lights, tyres and plates are not blue-grey
             and are left alone.

The texture ships in carhacks/assets/cars/REDBUICK (no Driver PC install needed). A machine without MIAMI.LEV, or without redcar.bmp, simply bakes without the bonus
car (the bake says so). The ramp needs only redcar.bmp.
"""

import colorsys
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "common"))

import fourbpp      # noqa: E402
import d1pool       # noqa: E402
import lev1         # noqa: E402
import pages1       # noqa: E402

NAME = "REDBUICK"
REF_LEVEL = "MIAMI"             # retail level whose model 5 is the hero car
REF_MODEL = 5
TEX_NAME = "redcar.bmp"

# Where the PC art may live, relative to DRIVER/LEVELS (the --levels directory).
SEARCH = (
    # shipped with JERICHO: JERICHO/MODS/carhacks/assets/cars/REDBUICK/redcar.bmp
    os.path.join("..", "..", "JERICHO", "MODS", "carhacks", "assets", "cars", "REDBUICK"),
    os.path.join("..", "..", "DRIVERPC", "Levels", "redbuick"),
    os.path.join("..", "..", "JERICHO", "MODS", "carhacks", "D1CARS", "redbuick"),
)

# A CLUT entry is "body paint" when it is a muted blue/purple: hue 200-300 degrees,
# some saturation, not near black. Measured on the used rows of sets 27/31/53: the
# body ramp sits at hue 240-270 with 8-25% saturation; chrome, plates, tyres and
# glass are neutral (0-4%) or warm.
# Rows decided by what the polys using them ARE (measured from the polys' own positions
# and UV rects, see build()): set 53's rows 24/25 are the windscreen and side glass,
# whose mottled blue-grey must stay glass, and rows 12/16/20 are the door and flank
# panels, which retail paints near-black (0x08-0x18) - the dark navy of the original
# hero car. In red those would read as black doors, so their entries are lifted by
# SIDE_GAIN before the ramp is looked up.
PAGE_RULES = {53: {"glass": (24, 25), "side": (12, 16, 20)}}
SIDE_GAIN = 3.4
# The PC car's hood/roof/trunk racing stripes (cream, measured on redcar.bmp): two bands
# either side of the centre line. Retail has no stripes, so they are painted onto the
# retail texels whose 3D position falls in a band, on the upward-facing rows below.
STRIPE_ROWS = {53: (0, 8)}
STRIPE_X = (28.0, 62.0)          # |x| in D1 raw units
STRIPE_MAX_Y = -5.0              # only upper surfaces (y is down-positive)
SIDE_MIN_VALUE = 0.02
BODY_HUE = (200.0, 300.0)
BODY_MIN_SAT = 0.05
BODY_MIN_VALUE = 0.10


def _flat(img):
    """Pixel list across Pillow versions (getdata is deprecated in the newest)."""
    return list(img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata())


def locate(levels_dir):
    """The folder holding redcar.bmp, or None."""
    candidates = [os.path.join(levels_dir, s) for s in SEARCH]
    # beside this tool tree (JERICHO/MODS/bake/tools/car -> JERICHO/MODS/carhacks/assets)
    candidates.insert(0, os.path.join(HERE, "..", "..", "..", "carhacks", "assets", "cars", "REDBUICK"))
    env = os.environ.get("JERICHO_REDBUICK_DIR")
    if env:
        candidates.insert(0, env)
    for c in candidates:
        if os.path.isfile(os.path.join(c, TEX_NAME)):
            return os.path.normpath(c)
    return None


def _lum(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def red_ramp(path):
    """[(luminance, (r, g, b))] measured from the red texels of the PC texture.

    A texel is body red when red clearly dominates (r >= 1.5 g and 1.5 b, r >= 50).
    Texels are binned by luminance (12 per bin) and each bin's mean colour is one
    ramp point, so brightness maps to the PC car's own red of that brightness."""
    from PIL import Image
    with Image.open(path) as img:
        px = _flat(img.convert("RGB"))
    bins = {}
    for c in px:
        if c[0] >= 50 and c[0] >= 1.5 * c[1] and c[0] >= 1.5 * c[2]:
            bins.setdefault(int(_lum(c) // 12), []).append(c)
    ramp = []
    for k in sorted(bins):
        v = bins[k]
        if len(v) >= 40:
            mean = tuple(sum(c[i] for c in v) / float(len(v)) for i in range(3))
            ramp.append((_lum(mean), mean))
    if len(ramp) < 4:
        raise SystemExit("%s: too few red texels to build a ramp" % path)
    return ramp


def ramp_colour(ramp, lum):
    """The ramp's colour at a luminance: linear between points, clamped at the ends."""
    if lum <= ramp[0][0]:
        return tuple(int(round(x)) for x in ramp[0][1])
    if lum >= ramp[-1][0]:
        return tuple(int(round(x)) for x in ramp[-1][1])
    for (l0, c0), (l1, c1) in zip(ramp, ramp[1:]):
        if l0 <= lum <= l1:
            t = (lum - l0) / (l1 - l0) if l1 > l0 else 0.0
            return tuple(int(round(c0[i] + (c1[i] - c0[i]) * t)) for i in range(3))
    return tuple(int(round(x)) for x in ramp[-1][1])


def is_body_paint(c):
    h, s, v = colorsys.rgb_to_hsv(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
    return BODY_HUE[0] <= h * 360.0 <= BODY_HUE[1] and s >= BODY_MIN_SAT and v >= BODY_MIN_VALUE


def recolour_entry(entry, ramp, set_id=None):
    """A page entry ([int n][n x 32-byte CLUT rows][stream]) with every body-paint
    CLUT entry re-painted from the ramp. Returns (new entry, entries changed).

    Index 0 is left alone (it is the transparent key on a car page). Rows named in
    PAGE_RULES are handled as glass (untouched) or flank panels (lifted)."""
    import struct
    rules = PAGE_RULES.get(set_id, {})
    n = struct.unpack_from("<i", entry, 0)[0]
    out = bytearray(entry)
    changed = 0
    for r in range(n):
        if r in rules.get("glass", ()):
            continue
        side = r in rules.get("side", ())
        base = 4 + r * fourbpp.CLUT_ROW_BYTES
        cols = fourbpp.clut_rgb(entry[base:base + fourbpp.CLUT_ROW_BYTES])
        new = list(cols)
        for i in range(1, fourbpp.CLUT_ROW_ENTRIES):
            c = cols[i]
            if side:
                h, sat, v = colorsys.rgb_to_hsv(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
                if v >= SIDE_MIN_VALUE and not (sat > 0.6 and v > 0.3):
                    new[i] = ramp_colour(ramp, min(_lum(c) * SIDE_GAIN, 255.0))
                    changed += 1
            elif is_body_paint(c):
                new[i] = ramp_colour(ramp, _lum(c))
                changed += 1
        out[base:base + fourbpp.CLUT_ROW_BYTES] = fourbpp.rgb_to_clut(new)
        # rgb_to_clut rewrites index 0 too: put the original word back so a
        # transparent key (0x0000) or STP bit survives untouched.
        out[base:base + 2] = entry[base:base + 2]
    return bytes(out), changed


def _page_entries(blob, wanted):
    """{set: page entry bytes} for the wanted sets of a retail level (either list)."""
    ofs, entries, ti = pages1.level_pages(blob)
    perm = {s: (o, z) for s, o, z in entries}
    off = sum((z + 2047) & ~2047 for _s, _o, z in entries)
    spec = {}
    for s, z in (ti["speclist"] if ti else []):
        spec[s] = (ofs + off, z)
        off += (z + 2047) & ~2047
    out = {}
    for s in wanted:
        o, z = perm.get(s) or spec.get(s) or (None, None)
        if o is not None:
            out[s] = blob[o:o + z]
    return out


def _tri_texels(uv3, pos3):
    """[(texel offset, interpolated 3D position)] over one UV triangle."""
    a, b, c = uv3
    den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if den == 0:
        return []
    out = []
    for y in range(max(min(a[1], b[1], c[1]), 0), min(max(a[1], b[1], c[1]), 255) + 1):
        for x in range(max(min(a[0], b[0], c[0]), 0), min(max(a[0], b[0], c[0]), 255) + 1):
            l1 = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / float(den)
            l2 = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / float(den)
            l3 = 1.0 - l1 - l2
            if l1 >= 0 and l2 >= 0 and l3 >= 0:
                out.append((y * 256 + x, [l1 * pos3[0][k] + l2 * pos3[1][k] + l3 * pos3[2][k]
                                          for k in range(3)]))
    return out


def paint_stripes(geom, pages, cream):
    """Paint the cream racing stripes into the recoloured pages (in place).

    Per (set, id) row: the stripe texels are found from the polys' 3D positions, the
    row's LEAST-used entry becomes the cream, and any other texel that used that entry
    is moved to its nearest remaining colour. Returns the number of texels painted."""
    V = geom["vertices"]
    painted = 0
    for set_id, ids in STRIPE_ROWS.items():
        if set_id not in pages:
            continue
        entry = pages[set_id]
        rows, raw = pages1.read_page(entry, 0, len(entry))
        idx = bytearray(fourbpp.decode_indices(raw))
        rows = list(rows)
        for rid in ids:
            tris = []
            for p in geom["polys"]:
                if p["set"] != set_id or p["id"] != rid or p["kind"] not in ("FT3", "FT4", "GT3", "GT4"):
                    continue
                q = p["v"]
                for t in ([(0, 1, 2)] if len(q) == 3 else [(0, 1, 2), (0, 2, 3)]):
                    tris.append(([p["uv"][i] for i in t], [V[q[i]] for i in t]))
            if not tris or rid >= len(rows):
                continue
            own, stripe = set(), set()
            for uv3, pos3 in tris:
                for off, pos in _tri_texels(uv3, pos3):
                    own.add(off)
                    if STRIPE_X[0] <= abs(pos[0]) <= STRIPE_X[1] and pos[1] <= STRIPE_MAX_Y:
                        stripe.add(off)
            if not stripe:
                continue
            cols = fourbpp.clut_rgb(rows[rid])
            use = [0] * 16
            for off in own - stripe:
                use[idx[off]] += 1
            slot = min(range(1, 16), key=lambda i: use[i])
            for off in own - stripe:                   # move other users off the slot
                if idx[off] == slot:
                    idx[off] = min((i for i in range(1, 16) if i != slot),
                                   key=lambda i: sum(abs(cols[i][k] - cols[slot][k]) for k in range(3)))
            for off in stripe:
                idx[off] = slot
            cols[slot] = cream
            rows[rid] = fourbpp.rgb_to_clut(cols)
            painted += len(stripe)
        import struct
        stream = fourbpp.encode_literal(fourbpp.encode_indices(bytes(idx))[::-1])
        pages[set_id] = struct.pack("<i", len(rows)) + b"".join(rows) + stream
    return painted


def build(levels_dir):
    """A bonus car, or None when MIAMI.LEV or the PC art is not on this machine.

    Returns {"name", "geom", "pages", "report", "assets"}. The geom is a bake.py
    record whose polys name retail set numbers inside the REDBUICK pseudo-level;
    `pages` is {set: page entry} for them."""
    src = locate(levels_dir)
    path = os.path.join(levels_dir, REF_LEVEL + ".LEV")
    if src is None or not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        blob = f.read()
    clean = dam = None
    for m, variants in lev1.car_models(blob):
        if m == REF_MODEL and variants.get("clean") is not None:
            clean, dam = variants["clean"], variants.get("damaged")
    if clean is None:
        return None

    geom = d1pool.geom_record(REF_MODEL, [(NAME, REF_MODEL, "clean")], clean, dam)
    geom["sources"] = [[NAME, REF_MODEL, "clean"]]

    sets = sorted({p["set"] for p in geom["polys"]
                   if p["kind"] in ("FT3", "FT4", "GT3", "GT4") and p["set"] not in (0, 255)})
    entries = _page_entries(blob, sets)
    missing = [s for s in sets if s not in entries]
    if missing:
        return None

    ramp = red_ramp(os.path.join(src, TEX_NAME))
    pages = {}
    changed = 0
    for s in sets:
        pages[s], n = recolour_entry(entries[s], ramp, s)
        changed += n
    striped = paint_stripes(geom, pages, (198, 163, 138))
    report = {
        "stripe_texels": striped,
        "source": src,
        "vertices": len(geom["vertices"]),
        "polys": len(geom["polys"]),
        "sets": sets,
        "entries_recoloured": changed,
        "ramp_points": len(ramp),
        "dent_vertices": len(geom.get("damaged_vertices") or []),
    }
    return {"name": NAME, "geom": geom, "pages": pages, "report": report, "assets": src}


def describe(b):
    r = b["report"]
    return ("%s: retail %s model %d (%d verts / %d polys), pages %s; %d body CLUT entries "
            "re-painted red from %d ramp points measured on %s; %d cream stripe texels; %d vertices carry D1's dent"
            % (b["name"], REF_LEVEL, REF_MODEL, r["vertices"], r["polys"],
               ",".join(str(s) for s in r["sets"]), r["entries_recoloured"],
               r["ramp_points"], os.path.join(r["source"], TEX_NAME), r["stripe_texels"],
               r["dent_vertices"]))


if __name__ == "__main__":
    lv = sys.argv[1] if len(sys.argv) > 1 else "src_rebuild/bin/Release_dev/DRIVER/LEVELS"
    got = build(lv)
    print(describe(got) if got else "no MIAMI.LEV or no %s found beside %s" % (TEX_NAME, lv))
