#!/usr/bin/env python3
"""pc_bank.py - turn the Driver 1 PC cars into declared car banks (bank.json).

Reads the PC level (read-only), and writes, for each car:

    <assets>/<NAME>/<NAME>.obj + .mtl     the mesh, PC units (bank scale 0.68267)
    <assets>/<NAME>/page<N>.png           the full-colour 256x256 page(s)
    <assets>/<NAME>/paint<k>_page<N>.png  civ colour variants (8-bit palettes)

and a ready-to-bake bank folder per group with bank.json and
cars/<id>/handling.json (cosmetics derived from the nearest Driver 2 car, the
same rule exportd2 uses for Driver 1 cars). The bake (carbank_bake.py) does
the colour reduction to 16-colour rows.

    python pc_bank.py --assets JERICHO/MODS/carhacks/assets/pccars \
        --out JERICHO/MODS/pcdriver1cars/banks

Page decode: see pc_export_all.page_layout (the layout is measured, Miami only).
Nothing is written to the Driver install.
"""

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pclev                      # noqa: E402
import pc_export_all as pcx       # noqa: E402
import cosmetics1                 # noqa: E402
import wheelgeom                  # noqa: E402
import exportd2                   # noqa: E402
import pc_colour                  # noqa: E402
import pc_paint                   # noqa: E402

PAGE_PLANS = {}                   # (civ|cop, page) -> pc_paint.plan_page result

SHARED_IDS = {}                   # shared page file -> (rects, ids)
COLOUR = pc_colour.DEFAULT        # rect grouping + the 16-bit pages (pc_colour.Config)

DEFAULT_LEVELS = "F:/Games/Driver You Are The Wheelman/Levels"
LEVEL, D3D = "miami_01.lev", "Miami.d3d"
SCALE = cosmetics1.SCALE            # 0.68267 = 2048/3000
WHEEL_RADIUS = 73 * SCALE           # the shared D1 CLEANWHEEL: 25 x 73 x 73
PAGE_KINDS = ("GT3", "GT4", "FT3", "FT4")

# palettes that read as distinct car colours on the civ pages (the others in
# the .d3d are tints for the cop / taxi / trucks sharing the page)
CIV_PALETTES = [4, 6, 8, 10, 2, 14]
TAXI_MODEL = "CIVCAR7CLEAN"   # carries the TAXION/TAXIOFF sign quads; kept to paint 0 (yellow)
CIV_PAGES = (64, 65)

# the fast bonus cars: 17 = the red Ferrari, 18 = the blue Thunderbird
BONUS_POWER = {"PLAYERCAR17CLEAN": 1.45, "PLAYERCAR18CLEAN": 1.3}

PLAYER_ORDER = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18]
GROUPS = [
    ("PC CARS 1", ["PLAYERCAR%dCLEAN" % n for n in PLAYER_ORDER[:10]]),
    ("PC CARS 2", ["PLAYERCAR%dCLEAN" % n for n in PLAYER_ORDER[10:]]),
    ("PC TRAFFIC", ["CIVCAR%dCLEAN" % n for n in range(1, 10)] + ["COPCARCLEAN"]),
]


# Newcastle's civilian bodies are Miami's in a different order (matched by mesh
# size); names with no entry (CIVCAR1, PLAYERCAR16) use the default estimate
AXLE_ALIAS = {}
NC_ALIAS = {"CIVCAR1": "-", "CIVCAR2": "CIVCAR1", "CIVCAR4": "CIVCAR9",
            "CIVCAR7": "CIVCAR4", "CIVCAR8": "CIVCAR7", "CIVCAR9": "CIVCAR8",
            "PLAYERCAR16": "-"}
# Newcastle's other bodies (CIVCAR3-9, cop) have no texture data in NC_01.lev
# (texindex 255) and are Miami's meshes, so only these four are baked
NC_GROUPS = [
    ("PC NEWCASTLE", ["PLAYERCAR16CLEAN", "PLAYERCAR1CLEAN", "CIVCAR1CLEAN", "CIVCAR2CLEAN"]),
]


# The red Buick: Newcastle's PLAYERCAR1 (127 vertices, the early Skylark that is the
# retail "redbuick" OBJ's mesh) is carried into PC CARS 2 as model 8, the first free
# slot (the bank has 7 of the 10 the car list shows). Its page is Newcastle's own
# (the red texture's layout is Miami's merged page, not this mesh's UVs) with the
# body-paint texels re-painted from the red measured off the PC red Buick texture.
RED_BUICK = {"bank": "PC CARS 2", "model": 8, "mesh": "PLAYERCAR1", "page": "page27.png"}
INCLUDE_RED_BUICK = False  # assets stay under cars/PC CARS 2_model8; set True to put it back on the list
RED_TEXTURE = os.path.join("..", "..", "..", "carhacks", "assets", "cars", "REDBUICK", "redcar.bmp")


def export_red_buick(nc_bank_dir, assets_dir):
    """Newcastle's PLAYERCAR1 car folder, its page re-painted red, into
    <assets>/_redbuick. Run with the PC NEWCASTLE bank."""
    import bonus_car
    import numpy as np
    from PIL import Image
    src = None
    for d in sorted(os.listdir(os.path.join(nc_bank_dir, "cars"))):
        if os.path.isfile(os.path.join(nc_bank_dir, "cars", d, RED_BUICK["mesh"] + ".obj")):
            src = os.path.join(nc_bank_dir, "cars", d)
    if not src:
        print("red Buick: no %s in %s" % (RED_BUICK["mesh"], nc_bank_dir))
        return False
    out = os.path.join(assets_dir, "_redbuick")
    os.makedirs(out, exist_ok=True)
    for fn in (RED_BUICK["mesh"] + ".obj", "handling.json"):
        shutil.copy(os.path.join(src, fn), os.path.join(out, fn))
    ramp = bonus_car.red_ramp(os.path.join(HERE, RED_TEXTURE))
    a = np.array(Image.open(os.path.join(src, RED_BUICK["page"])).convert("RGB"))
    cache = {}
    for y in range(a.shape[0]):
        for x in range(a.shape[1]):
            c = tuple(int(v) for v in a[y, x])
            if c == (0, 0, 0):
                continue                      # the page's colour key
            if c not in cache:
                cache[c] = (bonus_car.ramp_colour(ramp, bonus_car._lum(c))
                            if bonus_car.is_body_paint(c) else None)
            if cache[c]:
                a[y, x] = cache[c]
    Image.fromarray(a).save(os.path.join(out, RED_BUICK["page"]))
    return True


def add_red_buick(bank_dir, assets_dir):
    """Add the red Buick to a written PC CARS 2 bank as RED_BUICK["model"]: Newcastle's
    mesh and handling, the bank's own (Miami) wheels and sounds, no portrait yet."""
    src = os.path.join(assets_dir, "_redbuick")
    if not os.path.isdir(src):
        print("red Buick: run the --newcastle bank first (no %s)" % src)
        return False
    m = RED_BUICK["model"]
    cid = "%s_model%d" % (RED_BUICK["bank"], m)
    cdir = os.path.join(bank_dir, "cars", cid)
    os.makedirs(cdir, exist_ok=True)
    for fn in (RED_BUICK["mesh"] + ".obj", RED_BUICK["page"]):
        shutil.copy(os.path.join(src, fn), os.path.join(cdir, fn))
    h = json.load(open(os.path.join(src, "handling.json"), encoding="utf-8"))
    # a body page of its own set number (NC's "3" would collide with another car's set); the bank's
    # shared Miami wheel set (declared by model 3) and sounds serve it like models 4-7.
    used = [int(k) for c in os.listdir(os.path.join(bank_dir, "cars")) if c != cid
            for k in json.load(open(os.path.join(bank_dir, "cars", c, "handling.json"), encoding="utf-8"))["textures"] if k.isdigit()]
    body = [k for k in h["textures"] if k.isdigit()][0]
    newset = min(k for k in range(7, 12) if k not in used)       # a free set below the 12/13 the Miami pages take
    h["textures"][str(newset)] = h["textures"].pop(body)
    objp = os.path.join(cdir, RED_BUICK["mesh"] + ".obj")     # the OBJ names its page set in every usemtl
    txt = open(objp, encoding="utf-8").read()
    with open(objp, "w", encoding="utf-8", newline="") as f:
        f.write(txt.replace("usemtl set%s_" % body, "usemtl set%d_" % newset))
    h["model"] = m
    h["textures"].pop("portrait", None)
    h["textures"].pop("wheels", None)
    h["sounds"]["horn"]["wav"] = "../../shared/sounds/horn%d.wav" % (1 + (m - 1) % 3)
    json.dump(h, open(os.path.join(cdir, "handling.json"), "w", encoding="utf-8"), indent=1)
    bj = os.path.join(bank_dir, "bank.json")
    b = json.load(open(bj, encoding="utf-8"))
    d = b["declare"]
    d["order"] = [e for e in d["order"] if e["slot"] != m] + [{"slot": m, "car": cid}]
    d["order"].sort(key=lambda e: e["slot"])
    d["cars"][cid] = "cars/%s/handling.json" % cid
    json.dump(b, open(bj, "w", encoding="utf-8"), indent=2)
    return True


def nice(name):
    return name[:-5].lower() if name.endswith("CLEAN") else name.lower()


def donor_context(d2_levels, donor_city="CHICAGO"):
    donors = cosmetics1.load_donors(d2_levels)
    recs = donors[donor_city]
    bb = cosmetics1.donor_bodies(os.path.join(d2_levels, donor_city + ".LEV"))
    order = sorted(bb)
    halves = [cosmetics1.halves_from_bbox(bb[m]) for m in order]
    return recs, bb, order, halves


# axle positions as a fraction of body length from the body centre (rear, front):
# the midpoints of the two vertex columns that bound each wheel arch in the PC mesh
# (the arches are not cut into the silhouette, so they cannot be measured from it).
AXLES = {
    "CIVCAR1": (-.34, .235), "CIVCAR2": (-.31, .22), "CIVCAR3": (-.345, .255),
    "CIVCAR4": (-.36, .30), "CIVCAR5": (-.30, .235), "CIVCAR6": (-.275, .28),
    "CIVCAR7": (-.28, .255), "CIVCAR8": (-.295, .245), "CIVCAR9": (-.30, .245),
    "COPCAR": (-.30, .235), "PLAYERCAR1": (-.265, .255), "PLAYERCAR2": (-.33, .235),
    "PLAYERCAR3": (-.305, .265), "PLAYERCAR4": (-.33, .255), "PLAYERCAR5": (-.30, .265),
    "PLAYERCAR6": (-.295, .255), "PLAYERCAR7": (-.335, .25), "PLAYERCAR8": (-.295, .245),
    "PLAYERCAR9": (-.36, .19), "PLAYERCAR10": (-.325, .25), "PLAYERCAR11": (-.28, .28),
    "PLAYERCAR12": (-.31, .26), "PLAYERCAR13": (-.295, .265), "PLAYERCAR14": (-.28, .26),
    "PLAYERCAR15": (-.295, .245), "PLAYERCAR17": (-.36, .225), "PLAYERCAR18": (-.31, .265),
}

# raise the body on its wheels (units of the handling record; +y is down)
RIDE_LIFT = {"PLAYERCAR3": 10}
# wheel track (x) scale for cars whose donor track came out too narrow
TRACK = {"PLAYERCAR7": 1.06}


def derive_handling(verts, ctx, is_cop=False, name=""):
    recs, bb, order, halves = ctx
    bmin, bmax = wheelgeom.body_bbox(verts)
    half = [(bmax[i] - bmin[i]) / 2.0 * SCALE for i in range(3)]
    di = order[cosmetics1.donor_index(half, halves)]
    drec = recs[di]
    dcentres = cosmetics1.engine_wheel_positions(drec["wheelDisp"], drec["sA"][5])
    centres = wheelgeom.placement_from_donor(verts, bb[di], dcentres, SCALE)
    # a donor's wheelbase is a Driver 2 proportion (~0.49 of the body here), so
    # the axles are placed from the PC meshes' own wheel arches instead. Measured
    # on PLAYERCAR3/10 and CIVCAR2 (arch gap centres): -0.30 L and +0.25 L of the
    # body length (wheelbase ~0.55 L). The earlier +0.29 L put the front axle
    # ~0.04 L ahead of its arch.
    length = (bmax[2] - bmin[2]) * SCALE
    zc = (bmin[2] + bmax[2]) / 2.0 * SCALE
    key = AXLE_ALIAS.get(name.replace("CLEAN", ""), name.replace("CLEAN", ""))
    rear, front = AXLES.get(key, (-0.30, 0.25))
    lift = RIDE_LIFT.get(key, 0)
    trk = TRACK.get(key, 1.0)
    centres = [(x * trk, y + lift, zc + (rear if z < zc else front) * length)
               for x, y, z in centres]
    rec = cosmetics1.build_record(verts, SCALE, centres, WHEEL_RADIUS, drec,
                                  bb[di], is_cop=is_cop)
    return exportd2.cosmetics_fields(rec), di


SOUND_FILES = {"idle.wav": "idle.wav", "incar.wav": "incar.wav", "horn1.wav": "HORN1.WAV",
               "horn2.wav": "horn2.wav", "horn3.wav": "horn3.wav",
               "siren.wav": "PERFECTSIREN.WAV"}


def export_sounds(audio_dir, assets_dir):
    """Copy the PC game's car sounds. The PC game has ONE engine/idle loop
    (idle.wav, pitched with the revs), three horns and a siren loop, so every
    car shares them; the horns are spread over the cars."""
    out = os.path.join(assets_dir, "_sounds")
    os.makedirs(out, exist_ok=True)
    for dst, src in SOUND_FILES.items():
        shutil.copy(os.path.join(audio_dir, src), os.path.join(out, dst))


def export_wheels(lev, d3d, assets_dir):
    """The PC wheel pictures (page 1, bottom row): clean, fast blur, damaged.

    Each is a 64x64 tyre on black; the black outside the tyre is turned into
    the magenta key the bank uses for wheel sprites.
    """
    import numpy as np
    from PIL import Image
    offs = pcx.page_layout(lev, set(d3d))
    page = pcx.decode16(lev.blob, offs[1][0])
    out = os.path.join(assets_dir, "_wheels")
    os.makedirs(out, exist_ok=True)
    # CLEANWHEEL samples u 65-127, FASTWHEEL u 129-191, DAMWHEEL u 1-63
    for name, x0 in (("clean", 64), ("fast", 128), ("damaged", 0)):
        spr = page.crop((x0, 192, x0 + 64, 256)).convert("RGB")
        px = spr.load()
        # the tyre rubber is black and fills the whole circle, so the backdrop
        # is whatever lies outside it (a flood fill from the border would eat
        # the tyre)
        for y in range(64):             # stray specks outside the tyre
            for x in range(64):
                if (x - 31.5) ** 2 + (y - 31.5) ** 2 > 31.5 ** 2:
                    px[x, y] = (255, 0, 255)
        a = np.array(spr)
        key = (a == (255, 0, 255)).all(-1)
        # black rubber -> dark grey, clear of the darkest-shade slot the
        # bake and the engine special-case (the working Firebird wheels have
        # a dark grey tyre too)
        lo = np.maximum(a, 34)
        a[~key] = lo[~key]
        Image.fromarray(a).save(os.path.join(out, "wheel%s.png" % name))


def rect_rows(names, page, image, protect=0, rows=None):
    """([(x, y, w, h)] panels of `page`, texture id per panel) - see pc_colour."""
    rects = [(x, y, w + 1, h + 1) for _n, p, x, y, w, h in names if p == page]
    return rects, pc_colour.group_rects(rects, image,
                                         COLOUR if rows is None else __import__('dataclasses').replace(COLOUR, rows=rows), protect)


def make_idfn(page_rects, page):
    """Face -> texture id from the rect holding the face's UV centre."""
    if page_rects[0] == "polys":
        gid = page_rects[1]

        def poly_idfn(f):
            if f.texture != page or not f.uv:
                return 0
            return gid.get(tuple((int(u), int(v)) for u, v in f.uv), 0)
        return poly_idfn
    rects, ids = page_rects

    def idfn(f):
        if f.texture != page or not f.uv:
            return 0
        us = [u for u, _v in f.uv]
        vs = [v for _u, v in f.uv]
        cu, cv = sum(us) / len(us), sum(vs) / len(vs)
        best, bd = 0, 1e9
        for i, (x, y, w, h) in enumerate(rects):
            dx = max(x - cu, 0, cu - (x + w))
            dy = max(y - cv, 0, cv - (y + h))
            d = dx * dx + dy * dy
            if d < bd:
                best, bd = ids[i], d
        return best
    return idfn


def _opaque(img):
    """Exact black (0,0,0) is the engine's transparent texel: on a body or a
    tyre it punches a hole. Make real black the darkest OPAQUE shade (4,4,4 ->
    CLUT 0x0421). Transparency in a bank is declared with the magenta key."""
    import numpy as np
    from PIL import Image
    a = np.array(img.convert("RGB"))
    black = (a == 0).all(-1)
    a[black] = (4, 4, 4)
    return Image.fromarray(a)


SOUND_FILES = {"idle.wav": "idle.wav", "incar.wav": "incar.wav", "horn1.wav": "HORN1.WAV",
               "horn2.wav": "horn2.wav", "horn3.wav": "horn3.wav",
               "siren.wav": "PERFECTSIREN.WAV"}


def export_sounds(audio_dir, assets_dir):
    """Copy the PC game's car sounds. The PC game has ONE engine/idle loop
    (idle.wav, pitched with the revs), three horns and a siren loop, so every
    car shares them; the horns are spread over the cars."""
    out = os.path.join(assets_dir, "_sounds")
    os.makedirs(out, exist_ok=True)
    for dst, src in SOUND_FILES.items():
        shutil.copy(os.path.join(audio_dir, src), os.path.join(out, dst))


def export_wheels(lev, d3d, assets_dir):
    """The PC wheel pictures (page 1, bottom row): clean, fast blur, damaged.

    Each is a 64x64 tyre on black; the black outside the tyre is turned into
    the magenta key the bank uses for wheel sprites.
    """
    import numpy as np
    from PIL import Image
    offs = pcx.page_layout(lev, set(d3d))
    page = pcx.decode16(lev.blob, offs[1][0])
    out = os.path.join(assets_dir, "_wheels")
    os.makedirs(out, exist_ok=True)
    # CLEANWHEEL samples u 65-127, FASTWHEEL u 129-191, DAMWHEEL u 1-63
    for name, x0 in (("clean", 64), ("fast", 128), ("damaged", 0)):
        spr = page.crop((x0, 192, x0 + 64, 256)).convert("RGB")
        px = spr.load()
        # the tyre rubber is black and fills the whole circle, so the backdrop
        # is whatever lies outside it (a flood fill from the border would eat
        # the tyre)
        for y in range(64):             # stray specks outside the tyre
            for x in range(64):
                if (x - 31.5) ** 2 + (y - 31.5) ** 2 > 31.5 ** 2:
                    px[x, y] = (255, 0, 255)
        a = np.array(spr)
        key = (a == (255, 0, 255)).all(-1)
        # black rubber -> dark grey, clear of the darkest-shade slot the
        # bake and the engine special-case (the working Firebird wheels have
        # a dark grey tyre too)
        lo = np.maximum(a, 34)
        a[~key] = lo[~key]
        Image.fromarray(a).save(os.path.join(out, "wheel%s.png" % name))


BAYER4 = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def _kmeans_palette(px, k=16, iters=14):
    """k colours for the pixels `px` (N x 3), weighted by how often each
    5-bit-snapped colour occurs. kmeans++ start, Lloyd steps, perceptual
    channel weights."""
    import numpy as np
    # nearest 5-bit step, as snap555 rounds. Binning by `>> 3` and adding half a
    # step, then rounding half-to-even, pushed every shade in 8..15 up to 16 and
    # all of 0..7 to 8: the darkest tones of the PC art came out a step too light.
    snap = np.minimum((px.astype(int) + 4) >> 3, 31)
    keys = snap[:, 0] * 1024 + snap[:, 1] * 32 + snap[:, 2]
    uniq, cnt = np.unique(keys, return_counts=True)
    cnt = cnt.astype(float) ** 0.6        # keep glass tints / lights / trim
    col = np.stack([uniq // 1024, (uniq // 32) % 32, uniq % 32], 1) * 8.0
    if len(col) <= k:
        pal = col
    else:
        w = np.array([2.0, 4.0, 3.0])
        rng = np.random.RandomState(7)
        cent = [col[rng.choice(len(col), p=cnt / cnt.sum())]]
        for _ in range(k - 1):
            d = np.min([(((col - c) * w) ** 2).sum(1) for c in cent], axis=0)
            pr = d * cnt
            cent.append(col[rng.choice(len(col), p=pr / pr.sum())] if pr.sum()
                        else col[0])
        cent = np.array(cent)
        for _ in range(iters):
            d = (((col[:, None, :] - cent[None]) * w) ** 2).sum(-1)
            lab = d.argmin(1)
            for j in range(k):
                m = lab == j
                if m.any():
                    cent[j] = (col[m] * cnt[m, None]).sum(0) / cnt[m].sum()
        pal = cent
    pal = np.clip(np.round(pal / 8.0) * 8, 8, 248)      # 5-bit steps, never 0
    return np.unique(pal.astype(np.uint8), axis=0)


def prequantize(img, rects, ids, k=16, strength=14.0):
    """Reduce a full-colour page to <= k colours per texture id, nicely.

    Used for the 8-bit base pages (the cop, and a civ page baked with one
    paint). pc_colour.quantize_page was measured against this on the cop
    pages (docs/pc-civ-colour.md, step b) and is worse on every page, so
    this one stays; pc_colour.Config does not tune it.

    Every id (= one CLUT row in the bank) gets its own k-means palette over all
    its rects, then each rect is mapped to it with a 4x4 ordered dither, so
    gradients stay smooth instead of banding. The bake then sees <= 16 colours
    per row and keeps them exactly.
    """
    import numpy as np
    from PIL import Image
    a = np.array(img.convert("RGB"))
    out = a.copy()
    w = np.array([2.0, 4.0, 3.0])
    bay = (np.array(BAYER4, float) / 16.0 - 0.5) * strength
    for gid in sorted(set(ids)):
        rs = [r for r, i in zip(rects, ids) if i == gid]
        px = np.concatenate([a[y:y + h, x:x + wd].reshape(-1, 3)
                             for x, y, wd, h in rs])
        pal = _kmeans_palette(px, k).astype(float)
        for x, y, wd, h in rs:
            blk = a[y:y + h, x:x + wd].astype(float)
            yy, xx = np.mgrid[y:y + h, x:x + wd]
            blk = blk + bay[yy % 4, xx % 4][..., None]
            d = (((blk[:, :, None, :] - pal[None, None]) * w) ** 2).sum(-1)
            out[y:y + h, x:x + wd] = pal[d.argmin(-1)].astype(np.uint8)
    return Image.fromarray(out)


CIV_ROWS = 27      # CLUT rows per civ page (the engine copes with 27)
CIV_PROTECT = 8    # busiest panels keep a row of their own
CIV_IMGS = {}


def _lab(rgb):
    """sRGB 0-255 (..., 3) -> CIELAB."""
    import numpy as np
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    M = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]])
    xyz = c @ M.T / np.array([.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], -1)


LOWPASS = 2           # box passes over noisy texels (0 = keep the original dither)
LOWPASS_T = 40.0      # mean Lab distance (all paints) that marks a texel as noise


def _kmeans(X, k, seeds):
    """k-means in Lab; the first len(seeds) centres (brightest/darkest) stay put."""
    import numpy as np
    cent = [s for s in seeds]
    while len(cent) < k:
        d = np.min([((X - c) ** 2).sum(1) for c in cent], axis=0)
        cent.append(X[d.argmax()])
    cent = np.array(cent[:k], float)
    for _ in range(20):
        lab = (((X[:, None] - cent[None]) ** 2).sum(-1)).argmin(1)
        new = cent.copy()
        for j in range(k):
            m = lab == j
            if m.any():
                new[j] = X[m].mean(0)
        if np.allclose(new, cent, atol=.01):
            break
        cent = new
    return cent


CIV_JOINT = True   # civ paints: joint Oklab k-means (pc_colour.quantize_paints);
                   # False = the old index-snapping reduction below
CIV_DENOISE = None  # (t0, t1) = fit soften_paints' target instead of the page; off:
                    # it raised px on every civ page (docs/pc-civ-colour.md, g)
CIV_SALIENCE = (4.0, 10.0, 20.0, 2.0, 70.0, 20.0)  # pc_colour.salience: chroma, lightness


def civ_variant_images(blob, off, pals, variants, rects, rid):
    if CIV_JOINT:
        import numpy as np
        raws = [pcx.decode8(blob, off, pals[v % 30]).convert("RGB") for v in variants]
        # the declared key ("transparent": "000000") is a texel black in EVERY
        # paint; black in only some paints is a real dark colour
        key = np.all([(np.array(r) == 0).all(-1) for r in raws], 0)
        imgs = [_opaque(r) for r in raws]
        target = (pc_colour.soften_paints(imgs, key, *CIV_DENOISE)
                  if CIV_DENOISE else None)
        return pc_colour.quantize_paints(imgs, rects, rid, COLOUR, key=key,
                                         target=target, sal=CIV_SALIENCE)
    return _civ_variant_images_indexed(blob, off, pals, variants, rects, rid)


def _civ_variant_images_indexed(blob, off, pals, variants, rects, rid):
    """One image per paint, sharing ONE index structure (no smoothing).

    The bake gives paint k a colour per CLUT index, so every paint uses the same
    index per texel and each CLUT row holds 16 of the page's 256 indices. Per
    row, 16 indices are chosen by k-means in CIELAB over the six paints'
    colours together, seeded with the brightest and darkest texel so large
    dark glass cannot pull chrome dark, and each texel maps to the nearest.
    (There was a FIXED/VARIABLE split for indices all paints agree on; no
    index on the PC civ pages comes within 24 Lab of agreeing, so it never
    ran - docs/pc-civ-colour.md, step e.)
    """
    import numpy as np
    from PIL import Image
    idx = np.frombuffer(bytes(blob[off:off + 65536]), np.uint8).reshape(256, 256).copy()
    P = np.array([[pals[v % 30][i] for i in range(256)] for v in variants], float)
    L = _lab(P)                                           # V,256,3
    Lv = L.transpose(1, 0, 2).reshape(256, -1)            # 256,V*3
    # The page is a heavily dithered 8-bit texture (glass, lamps and grilles are
    # index noise in EVERY palette); the PC game shows it bilinear-filtered, so it
    # reads as smooth. Nearest sampling here shows the noise, so texels that clash
    # with their neighbours are low-passed (box 3x3) before the 16 colours are
    # chosen; smooth bodies are untouched.
    Ft = Lv[idx]
    if LOWPASS:
        pad = np.pad(Ft, ((1, 1), (1, 1), (0, 0)), mode="edge")
        nb = [pad[dy:dy + 256, dx:dx + 256] for dy in range(3) for dx in range(3)]
        noise = sum(np.sqrt(((Ft - n) ** 2).sum(-1)) for n in nb) / 8.0
        noisy = (noise > LOWPASS_T)[..., None]
        for _ in range(LOWPASS):
            pad = np.pad(Ft, ((1, 1), (1, 1), (0, 0)), mode="edge")
            box = sum(pad[dy:dy + 256, dx:dx + 256] for dy in range(3) for dx in range(3)) / 9.0
            Ft = np.where(noisy, box, Ft)
    rep = idx.copy()
    for gid in sorted(set(rid)):
        mask = np.zeros((256, 256), bool)
        for (x, y, w, h), g in zip(rects, rid):
            if g == gid:
                mask[y:y + h, x:x + w] = True
        ys, xs = np.nonzero(mask)
        if len(ys) == 0 or len(np.unique(idx[ys, xs])) <= 16:
            continue
        X = Ft[ys, xs] if LOWPASS else Lv[idx[ys, xs]]
        lum = X[:, 0::3].sum(1)
        cent = _kmeans(X, 16, [X[lum.argmax()], X[lum.argmin()]])
        ri = np.unique((((cent[:, None] - Lv[None]) ** 2).sum(-1)).argmin(1))
        rep[ys, xs] = ri[(((X[:, None] - Lv[ri][None]) ** 2).sum(-1)).argmin(1)]
    return [_opaque(Image.fromarray(P[k][rep].astype(np.uint8)))
            for k in range(len(variants))]


# The PC art's exact-black texels are NOT clean cut-outs: they are ragged specks
# through the dark wheel-arch / underside art. Kept as 0x0000 (transparent) they
# show the road through the car ("swiss cheese"), so by default they bake opaque.
KEEP_PC_CUTOUTS = False
OPAQUE_FLOOR = 48                 # darkest opaque channel value on a page with cut-outs


def _keep_clear(raw, full, rects, rid):
    """The reduced page, with the PC art's transparent texels kept transparent.

    The PC game colour-keys exact black (0,0,0): the semicircle cut out of each
    side panel for the wheel, the gaps in the underside. `_opaque` stops real
    black punching holes through the colour reduction, which also threw those
    cut-outs away. They are put back here as exact (0,0,0), inside the named
    texture rects only (the black between them is unused page). A page that
    declares no key bakes (0,0,0) to CLUT 0x0000, the engine's transparent
    texel, and nothing else lands there. The black takes one entry of a CLUT
    row, so a page that has cut-outs is reduced to 15 colours a row, not 16."""
    if not KEEP_PC_CUTOUTS:
        return prequantize(full, rects, rid)
    import dataclasses
    import numpy as np
    from PIL import Image
    clear = (np.array(raw.convert("RGB")) == 0).all(-1)
    inside = np.zeros(clear.shape, bool)
    for x, y, w, h in rects:
        inside[y:y + h, x:x + w] = True
    clear &= inside
    if not clear.any():
        return prequantize(full, rects, rid)
    cfg = dataclasses.replace(COLOUR, colours=COLOUR.colours - 1)
    a = np.array(pc_colour.quantize_page(full, rects, rid, cfg).convert("RGB"))
    a = np.maximum(a, OPAQUE_FLOOR)     # keep every opaque shade clear of black
    a[clear] = (0, 0, 0)
    return Image.fromarray(a)


def build_assets(lev, d3d, models, assets_dir, palettes):
    """Write OBJ + PNGs for every wanted model. Returns {name: info}.

    16-bit player-car pages live beside the car's OBJ. The civ pages (64/65,
    8-bit) are one pair for every civ car, so they are written once into
    <assets>/_shared (the cop's own palette variants get a "cop_" prefix).
    """
    offsets = pcx.page_layout(lev, set(d3d))
    pals = pcx.load_palettes(lev)
    ts, to = pclev.lump_of(lev.lumps, 5)
    texnames = pclev.texture_names(lev.blob, to, ts)
    shared = os.path.join(assets_dir, "_shared")
    info = {}
    PAGE_PLANS.clear()
    polys_by = {}              # (civ|cop, page) -> every face poly's UVs on that page
    for m in models:
        kind = "cop" if m.name.startswith("COPCAR") else (
            "civ" if m.name.startswith("CIVCAR") else None)
        if kind:
            for f in lev.effective(m)[2]:
                if f.kind in PAGE_KINDS and f.texture and f.uv and len(f.uv) >= 3:
                    polys_by.setdefault((kind, f.texture), set()).add(
                        tuple((int(u), int(v)) for u, v in f.uv))
    for m in models:
        verts, norms, faces, _t = lev.effective(m)
        pages = sorted(set(f.texture for f in faces
                           if f.kind in PAGE_KINDS and f.texture))
        d = os.path.join(assets_dir, m.name[:-5])
        os.makedirs(d, exist_ok=True)
        civ = m.name.startswith(("CIVCAR", "COPCAR"))
        cop = m.name.startswith("COPCAR")
        files = {}          # page -> (folder, [png names: base, paint1..])
        idfns16 = {}
        for p in pages:
            off, is8 = offsets[p]
            names = []
            if is8 and (civ or cop):
                # civ / cop pages: rows planned on the faces' UV cover (pc_paint)
                os.makedirs(shared, exist_ok=True)
                kind = "cop" if cop else "civ"
                variants = [0] if cop else palettes
                pre = "cop_" if cop else ""
                if (kind, p) not in PAGE_PLANS:
                    PAGE_PLANS[(kind, p)] = pc_paint.plan_page(
                        polys_by[(kind, p)], lev.blob, off, pals, variants)
                imgs, gid, _rep = PAGE_PLANS[(kind, p)]
                for k, im in enumerate(imgs):
                    fn = pre + (("page%d.png" % p) if k == 0 else
                                ("paint%d_page%d.png" % (k, p)))
                    _opaque(im).save(os.path.join(shared, fn))
                    names.append(fn)
                SHARED_IDS[names[0]] = ("polys", gid)
                files[p] = (shared, names)
                continue
            if is8:
                os.makedirs(shared, exist_ok=True)
                variants = [palettes[0]]
                for k, pi in enumerate(variants):
                    fn = ("page%d.png" % p) if k == 0 else ("paint%d_page%d.png" % (k, p))
                    path = os.path.join(shared, fn)
                    if os.path.exists(path) and k == 0 and fn not in SHARED_IDS:
                        img = _opaque(pcx.decode8(lev.blob, off, pals[pi % 30]))
                        SHARED_IDS[fn] = rect_rows(texnames, p, img)
                    if not os.path.exists(path):
                        img = _opaque(pcx.decode8(lev.blob, off, pals[pi % 30]))
                        if k == 0:
                            rects, rid = rect_rows(texnames, p, img)
                            SHARED_IDS[fn] = (rects, rid)
                            img = prequantize(img, rects, rid)
                        img.save(path)
                    names.append(fn)
                files[p] = (shared, names)
            else:
                fn = "page%d.png" % p
                raw = pcx.decode16(lev.blob, off)
                full = _opaque(raw)
                full.save(os.path.join(d, "full_" + fn))      # untouched art
                rects, rid = rect_rows(texnames, p, full)
                reduced = _keep_clear(raw, full, rects, rid)
                reduced.save(os.path.join(d, fn))
                files[p] = (d, [fn])
                idfns16[p] = make_idfn((rects, rid), p)
        setmap = {p: i + 1 for i, p in enumerate(pages)}
        # 8-bit (civ / cop) pages: ids chosen here so a page needs <= 8 rows
        from PIL import Image
        idfns = dict(idfns16)
        for p in pages:
            folder, fns = files[p]
            if p in idfns:
                continue
            if os.path.basename(folder) == "_shared":
                idfns[p] = make_idfn(SHARED_IDS[fns[0]], p)
        idfn = (lambda f: idfns[f.texture](f) if f.texture in idfns else 0)
        obj = os.path.join(d, m.name[:-5] + ".obj")
        pclev.write_obj(obj, verts, norms, faces, name=m.name, setmap=setmap,
                        idfn=idfn)
        info[m.name] = {"dir": d, "obj": os.path.basename(obj), "pages": pages,
                        "setmap": setmap, "files": files, "verts": verts,
                        "nverts": len(verts), "nfaces": len(faces)}
    return info


def write_bank(out_dir, name, models, info, ctx, assets_dir):
    """bank.json + cars/<id>/{handling.json, obj} + shared/textures for a group.

    A bank is self-contained: the assets are COPIED in. Pages used by more than
    one car (the civ pair) are written once under shared/textures and every car
    names the same set id, so the bake carries them once.
    """
    if os.path.isdir(out_dir):
        for sub in ("cars", "build", "shared"):
            shutil.rmtree(os.path.join(out_dir, sub), ignore_errors=True)
    os.makedirs(os.path.join(out_dir, "cars"), exist_ok=True)
    shared = os.path.join(out_dir, "shared", "textures")
    os.makedirs(shared, exist_ok=True)
    for fn in ("wheelclean.png", "wheelfast.png", "wheeldamaged.png"):
        shutil.copy(os.path.join(assets_dir, "_wheels", fn),
                    os.path.join(shared, fn))

    snd = os.path.join(out_dir, "shared", "sounds")
    os.makedirs(snd, exist_ok=True)
    for fn in SOUND_FILES:
        shutil.copy(os.path.join(assets_dir, "_sounds", fn), snd)

    import displaynames
    pc_pack, pc_labels = displaynames.lookup("driver1_pc", name)
    next_set = 1
    set_of = {}                 # (folder, tuple(names)) -> set id
    order, cars = [], {}
    first = True
    for slot, mname in enumerate(models, start=1):
        i = info[mname]
        car_id = "%s_model%d" % (name, slot)
        cdir = os.path.join(out_dir, "cars", car_id)
        os.makedirs(cdir, exist_ok=True)
        textures, setmap = {}, {}
        for p in i["pages"]:
            folder, names = i["files"][p]
            is_shared = os.path.basename(folder) == "_shared"
            taxi = (mname == TAXI_MODEL and is_shared and not names[0].startswith("cop"))
            srcnames = names
            if taxi:
                # the taxi is always yellow: its own copy of the page pair with no
                # paint variants, so the engine sees one colour and never rolls one
                names = ["taxi_" + names[0]]
            key = (folder, tuple(names))
            if key not in set_of:
                set_of[key] = next_set
                next_set += 1
                dst = shared if is_shared else cdir
                for fn, src in zip(names, srcnames):
                    shutil.copy(os.path.join(folder, src), os.path.join(dst, fn))
            sid = set_of[key]
            setmap[p] = sid
            rel = "../../shared/textures/" if is_shared else ""
            entry = {"png": rel + names[0]}
            # split stays "auto": the bake joins UV islands whose colours fit
            # one row, and our pages already hold <= 16 colours per texture id
            if len(names) > 1:
                entry["paints"] = {"c%d" % k: {"image": rel + fn}
                                   for k, fn in enumerate(names[1:], start=1)}
            textures[str(sid)] = entry
        _copy_obj_renumbered(os.path.join(i["dir"], i["obj"]),
                             os.path.join(cdir, i["obj"]),
                             {i["setmap"][p]: setmap[p] for p in i["pages"]})
        is_cop = mname.startswith("COPCAR")
        handling, di = derive_handling(i["verts"], ctx, is_cop=is_cop, name=mname)
        if mname in BONUS_POWER:      # the two fast bonus cars
            handling["powerRatio"] = int(handling["powerRatio"] * BONUS_POWER[mname])
            handling["traction"] = int(handling["traction"] * 1.1)
        sp = "../../shared/sounds/"
        # 22050 Hz kept (the default 16000 cap muffles it); incar.wav is 4.6 s
        # but the SPU holds ~16 KB a sample, so cut a seamless
        # loop (best-matching end point) out of the steady part
        sounds = {"engine": {"wav": sp + "incar.wav", "loop": True,
                             "rate": 22050, "trim": [1.0, 2.2576]},
                  "idle": {"wav": sp + "idle.wav", "loop": True,
                           "rate": 22050},
                  "max_rate": 22050}
        if is_cop:
            sounds["siren"] = {"wav": sp + "siren.wav", "loop": True,
                               "rate": 11025}
            sounds["cop"] = True
        else:
            sounds["horn"] = {"wav": sp + "horn%d.wav" % (1 + (slot - 1) % 3),
                              "loop": False, "rate": 11025}
        h = {"model": slot, "clean": i["obj"], "textures": textures,
             "sounds": sounds, "handling": handling}
        if pc_labels.get(mname):
            h["display_name"] = pc_labels[mname]
        if first:
            # one wheel set for the whole bank: a page of its own (magenta
            # backdrop, keyed out) that the three sprites are composited into
            wset = next_set
            next_set += 1
            _wheel_page(os.path.join(cdir, "wheelpage.png"))
            textures[str(wset)] = {"png": "wheelpage.png",
                                   "transparent": "ff00ff",
                                   "transparent_tolerance": 0}
            h["textures"]["wheels"] = {
                k: {"png": "../../shared/textures/wheel%s.png" % src,
                    "set": wset, "island": isl,
                    "transparent": "ff00ff", "transparent_tolerance": 0}
                for k, src, isl in (("clean", "clean", [0, 0, 64, 64]),
                                    ("damaged", "damaged", [64, 0, 128, 64]),
                                    ("fast", "fast", [128, 0, 192, 64]))}
            first = False
        json.dump(h, open(os.path.join(cdir, "handling.json"), "w"), indent=2)
        order.append({"slot": slot, "car": car_id})
        cars[car_id] = "cars/%s/handling.json" % car_id
        print("  %-14s -> %s slot %d  sets %s  D2 donor model %d"
              % (mname, name, slot, sorted(setmap.values()), di))
    bank = {
        "city": name, "lev": "build/%s.LEV" % name,
        "lcf": "build/%s.LCF" % name, "build_dir": "build",
        "manifest": "%s.json" % name,
        "declare": {"schema": 1, "name": name, "scale": SCALE,
                    "order": order, "palette_from_pages": True,
                    "auto_textures": True, "cars": cars},
    }
    if pc_pack:
        bank["declare"]["display_name"] = pc_pack
    json.dump(bank, open(os.path.join(out_dir, "bank.json"), "w"), indent=2)


def bake_and_install(bank_dir, name):
    """Bake bank.json into build/, copy the loadable pair beside it, write the
    stage scripts (rebake.bat, playtest.bat, preview.bat, wizard.bat)."""
    import subprocess
    import make_write_scripts
    out = os.path.join(bank_dir, "build")
    log = os.path.join(bank_dir, "bake.log")
    with open(log, "w") as fh:
        rc = subprocess.call([sys.executable,
                              os.path.join(HERE, "carbank_bake.py"),
                              os.path.join(bank_dir, "bank.json"), "-o", out],
                             stdout=fh, stderr=subprocess.STDOUT)
    text = open(log, errors="replace").read()
    ok = [ln.strip() for ln in text.splitlines() if "bank ok" in ln]
    if rc or not ok:
        print("  BAKE FAILED for %s - see %s" % (name, log))
        return False
    print("  " + ok[0])
    for ext in (".LEV", ".LCF"):
        shutil.copy(os.path.join(out, name + ext), bank_dir)
    for ext in (".RAW",):
        if os.path.exists(os.path.join(out, name + ext)):
            shutil.copy(os.path.join(out, name + ext), bank_dir)
    make_write_scripts.write(bank_dir, name, force=True)
    os.remove(log)
    return True


def _copy_obj_renumbered(src, dst, renum):
    """Copy an OBJ + MTL, renaming material setN_ -> set<renum[N]>_."""
    import re
    base = os.path.splitext(src)[0]

    def fix(text):
        return re.sub(r"set(\d+)_", lambda m: "set%d_" % renum.get(
            int(m.group(1)), int(m.group(1))), text)
    s = open(src).read()
    open(dst, "w").write(fix(s))
    if os.path.exists(base + ".mtl"):
        open(os.path.splitext(dst)[0] + ".mtl", "w").write(
            fix(open(base + ".mtl").read()))


def _wheel_page(path):
    from PIL import Image
    Image.new("RGB", (256, 256), (255, 0, 255)).save(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--levels", default=DEFAULT_LEVELS)
    ap.add_argument("--audio", help="PC Audio/sounds folder (default: beside Levels)")
    ap.add_argument("--assets", required=True, help="pccars assets folder")
    ap.add_argument("--out", required=True, help="folder to hold the bank folders")
    ap.add_argument("--d2", help="Driver 2 LEVELS folder (*.LCF donors)")
    ap.add_argument("--bake", action="store_true",
                    help="also bake each bank, install the LEV/LCF and write the .bat scripts")
    ap.add_argument("--newcastle", action="store_true",
                    help="bake NC_01.lev's cars (PC NC CARS, PC NC TRAFFIC) instead of Miami's")
    ap.add_argument("--groups", help="comma list of 'PC CARS 1','PC CARS 2','PC TRAFFIC' (default all)")
    args = ap.parse_args(argv)
    global LEVEL, D3D, GROUPS
    if args.newcastle:
        LEVEL, D3D = "NC_01.lev", "NC_01.d3d"
        GROUPS = NC_GROUPS
        AXLE_ALIAS.update(NC_ALIAS)

    d2 = args.d2 or exportd2.d1_donor_levels(os.path.join(args.levels, LEVEL))
    if not d2:
        print("no Driver 2 LEVELS folder with .LCF donors; pass --d2")
        return 1
    ctx = donor_context(d2)
    lev = pclev.Level(os.path.join(args.levels, LEVEL))
    d3d = pcx.parse_d3d(os.path.join(args.levels, D3D))
    want = {n for _g, ms in GROUPS for n in ms}
    models = [m for m in lev.models if m.name in want]
    print("decoding %d cars" % len(models))
    palettes = list(CIV_PALETTES)
    # Newcastle page 1 does not put the wheel sprites at Miami's measured
    # bottom-row offsets, so PC NEWCASTLE reuses Miami's wheel pictures.
    if args.newcastle:
        miami_lev = os.path.join(args.levels, "miami_01.lev")
        miami_d3d = os.path.join(args.levels, "Miami.d3d")
        if not (os.path.isfile(miami_lev) and os.path.isfile(miami_d3d)):
            print("PC NEWCASTLE wheels come from Miami; missing %s or %s"
                  % (miami_lev, miami_d3d))
            return 1
        export_wheels(pclev.Level(miami_lev), pcx.parse_d3d(miami_d3d),
                      args.assets)
        print("wheels: Miami (miami_01.lev page 1), not NC_01.lev")
    else:
        export_wheels(lev, d3d, args.assets)
    export_sounds(args.audio or os.path.join(os.path.dirname(args.levels.rstrip("/\\")), "Audio", "sounds"), args.assets)
    info = build_assets(lev, d3d, models, args.assets, palettes)
    by_name = {m.name: m for m in models}
    sel = set(g.strip() for g in args.groups.split(",")) if args.groups else None
    for gname, ms in GROUPS:
        if sel and gname not in sel:
            continue
        print(gname)
        write_bank(os.path.join(args.out, gname.lower().replace(" ", "")), gname,
                   [n for n in ms if n in info], info, ctx, args.assets)
        bdir = os.path.join(args.out, gname.lower().replace(" ", ""))
        if args.newcastle and gname == "PC NEWCASTLE":
            export_red_buick(bdir, args.assets)
        elif gname == RED_BUICK["bank"]:
            add_red_buick(bdir, args.assets) if INCLUDE_RED_BUICK else False
        if args.bake:
            bake_and_install(os.path.join(args.out, gname.lower().replace(" ", "")), gname)
    return 0


if __name__ == "__main__":
    sys.exit(main())
